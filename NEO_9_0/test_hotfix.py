import csv,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import storage
from storage import Repository,save,read
class HotfixTests(unittest.TestCase):
    def test_temporary_access_denial_is_retried(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'in_progress.json';save(p,{'tick':25})
            replace=storage.os.replace;calls=[]
            def blocked(src,dest):
                calls.append(dest)
                if len(calls)<3:
                    self.assertEqual(read(p)['tick'],25)
                    raise PermissionError(13,'simulated Windows denial')
                return replace(src,dest)
            with patch.object(storage.os,'replace',side_effect=blocked),patch.object(storage.time,'sleep'):
                save(p,{'tick':50})
            self.assertEqual(len(calls),3);self.assertEqual(read(p)['tick'],50)
            self.assertEqual(list(p.parent.glob('*.tmp')),[])
    def test_permanent_failure_preserves_previous_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            repo=Repository(d);w,spec=repo.start(limit=3);w.step()
            previous=repo.pending.read_bytes()
            with patch.object(storage.os,'replace',side_effect=PermissionError(13,'denied')),patch.object(storage.time,'sleep'):
                with self.assertRaises(PermissionError):repo.mark(w,spec)
            self.assertEqual(repo.pending.read_bytes(),previous);self.assertEqual(spec['tick'],0)
            repo.mark(w,spec);self.assertEqual(read(repo.pending)['tick'],1)
    def test_archive_failure_does_not_increment_memory(self):
        with tempfile.TemporaryDirectory() as d:
            repo=Repository(d);w,spec=repo.start(limit=2)
            while w.step():pass
            actual=storage.save
            def deny_history(p,obj):
                if str(p).endswith('.gz'):raise PermissionError('denied')
                return actual(p,obj)
            with patch.object(storage,'save',side_effect=deny_history):
                with self.assertRaises(PermissionError):repo.commit(w,spec)
            self.assertEqual(w.memory[0].data['lives'],0)
            repo.commit(w,spec);self.assertEqual(repo.state()['agents'][0]['lives'],1)
    def test_retry_after_archive_written(self):
        with tempfile.TemporaryDirectory() as d:
            repo=Repository(d);w,spec=repo.start(limit=2)
            while w.step():pass
            actual=storage.save
            def deny_export(p,obj):
                if Path(p).name=='memory.json':raise PermissionError('denied')
                return actual(p,obj)
            with patch.object(storage,'save',side_effect=deny_export):
                with self.assertRaises(PermissionError):repo.commit(w,spec)
            f=repo.files()[0];before=f.read_bytes();self.assertTrue(repo.pending.exists())
            repo.commit(w,spec)
            self.assertEqual(f.read_bytes(),before)
            self.assertFalse(repo.pending.exists());self.assertEqual(len(repo.files()),1)
            self.assertEqual(read(repo.memfile)['agents'][0]['lives'],1)
            self.assertEqual(len(list(csv.DictReader((repo.path/'statistics.csv').open()))),1)
    def test_restart_after_statistics_failure(self):
        with tempfile.TemporaryDirectory() as d:
            repo=Repository(d);w,spec=repo.start(limit=2)
            while w.step():pass
            actual=storage.atomic_write
            def deny_csv(p,writer):
                if Path(p).name=='statistics.csv':raise PermissionError('denied')
                return actual(p,writer)
            with patch.object(storage,'atomic_write',side_effect=deny_csv):
                with self.assertRaises(PermissionError):repo.commit(w,spec)
            self.assertTrue(repo.pending.exists())
            again,s2=Repository(d).start(limit=1)
            self.assertEqual(s2['number'],2);self.assertEqual(again.memory[0].data['lives'],1)
            self.assertEqual(len(list(csv.DictReader((repo.path/'statistics.csv').open()))),1)
if __name__=='__main__':unittest.main()
