"""In-memory negative control: load only the old method from the recorded Git blob."""
import ast,subprocess,unittest
from unittest.mock import patch
from stage_e import work_site
from check import Personal
blob=subprocess.check_output(['git','show','19a8a6ea:backend/stage_e/work_site.py'])
site,=[x for x in ast.parse(blob).body if isinstance(x,ast.ClassDef) and x.name=='Site']
method,=[x for x in site.body if isinstance(x,ast.FunctionDef) and x.name=='_review_step']
ns=dict(vars(work_site))
exec(compile(ast.Module(body=[method],type_ignores=[]),'baseline-work-site','exec'),ns)
class Control(Personal):
    def step(self,label):
        super().step(label)
        if label=='reviewHeld' and self.remote.with_suffix('.held-addendum').is_file():
            with patch.object(work_site.Site,'_review_step',ns['_review_step']):
                super().step(None)
            super().step(label)
            self.compared=True
    def test_compare(self):
        self.compared=False
        super().test_addendum()
        self.assertTrue(self.compared)
if __name__=='__main__': unittest.main(defaultTest='Control.test_compare',verbosity=2)
