import copy
import unittest
from attempts import PIN,validate,project


class Attempts(unittest.TestCase):
    def setUp(self):
        fixed=dict(identity=PIN,owner='o',tenant='t',commit='c',image='i',revision='r',benchmark='office',experiment='test')
        self.records=dict(old=dict(**fixed,run_id='old',ids=['a','b'],inputs={'a':1,'b':2}),
                          new=dict(**fixed,run_id='new',ids=['a'],inputs={'a':1}))
        self.auth={'a':dict(run='old',sample=1)}

    def validate(self,complete=True):
        return validate(self.records,{'old'},self.auth,complete)

    def test_selection(self):
        before=copy.deepcopy(self.records)
        self.assertEqual(self.validate(),({'a':'old','b':'old'},{'a':'new','b':'old'}))
        self.assertEqual(project(self.records['old'],self.auth)['ids'],['b'])
        self.assertEqual(self.records,before)

    def test_pending(self):
        del self.records['new']
        self.assertEqual(self.validate(False)[1],{'b':'old'})
        with self.assertRaises(ValueError):self.validate()

    def test_third(self):
        self.records['extra']=dict(self.records['new'],run_id='extra')
        with self.assertRaises(ValueError):self.validate()

    def test_explicit_third_only(self):
        extra={'a':dict(run='new')}
        def check(complete=True):
            return validate(self.records,{'old'},self.auth,complete,extra)[1]
        self.assertEqual(check(False),{'b':'old'})
        with self.assertRaises(ValueError):check()
        self.records['third']=dict(self.records['new'],run_id='third')
        self.assertEqual(check(),{'b':'old','a':'third'})
        self.records['fourth']=dict(self.records['new'],run_id='fourth')
        with self.assertRaises(ValueError):check()

    def test_drift(self):
        for change in (dict(inputs={'a':2}),dict(commit='other'),dict(ids=['b'],inputs={'b':2}),dict(identity='unknown')):
            with self.subTest(change=change):
                previous=self.records['new']
                self.records['new']=dict(previous,**change)
                with self.assertRaises(ValueError):self.validate()
                self.records['new']=previous
