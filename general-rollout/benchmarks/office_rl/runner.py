"""Fresh networkless LibreOffice verifier. Files and rules never share the solve guest."""
import base64,json,subprocess,sys,tempfile,zipfile,os
from pathlib import Path
from xml.etree import ElementTree

ROOT=Path('/tests')
RESULT=Path('/logs/verifier/result.json')
RESULT.parent.mkdir(parents=True,exist_ok=True)


def render(path,root,ext):
    work=root/ext
    work.mkdir()
    proc=subprocess.run(['soffice','-env:UserInstallation='+(root/'profile').as_uri(),'--headless','--convert-to',ext,'--outdir',str(work),str(path)],timeout=120,capture_output=True)
    out=work/(path.stem+'.'+ext)
    if proc.returncode or not out.is_file() or not out.stat().st_size:
        raise RuntimeError("renderer")
    return out


def check(item,root):
    from officerl_rules.engine import ScoreContext,score_app,SCORER_FAULT_ERROR_CODES
    app=item['app']
    ext='docx' if app=='Word' else 'pptx'
    student=root/('answer.'+ext)
    seed=base64.b64decode(item['seed'],validate=True)
    raw=base64.b64decode(item['student'],validate=True)
    if not raw:return dict(score=0,label='missing')
    student.write_bytes(raw)
    try:
        with zipfile.ZipFile(student) as z:
            main='word/document.xml' if ext=='docx' else 'ppt/presentation.xml'
            if main not in z.namelist() or z.testzip() or '[Content_Types].xml' not in z.namelist():raise ValueError()
            tree=ElementTree.fromstring(z.read(main))
            count=len(tree.findall('.//{*}'+('sectPr' if ext=='docx' else 'sldId')))
    except (ValueError,zipfile.BadZipFile,ElementTree.ParseError):
        return dict(score=0,label='invalid_package')
    pdf=render(student,root,'pdf')
    if not pdf.read_bytes().startswith(b'%PDF'):raise RuntimeError('invalid PDF')
    saved=render(student,root,ext)
    def evaluate(definition,path=student):
        ctx=ScoreContext(root,{},seed=seed)
        lines=score_app(app,definition,path,ctx)
        faults=sum(r.error_code in SCORER_FAULT_ERROR_CODES for g in lines for r in g.rules)
        return dict(groups=len(lines),passed=sum(g.passed for g in lines),faults=faults)
    if item.get('control'):
        def synthetic(n):
            rule=dict(name="word_section_count" if app=="Word" else "ppt_slide_count",params=dict(expected_count=n),id='count',error_message='count mismatch')
            return dict(groups=[dict(rules=[rule],full_score=1,logic='AND')])
        return dict(gold=evaluate(synthetic(count)),negative=evaluate(synthetic(count+1)),resaved=evaluate(synthetic(count),saved),seed=evaluate(item['rules']),rendered=True)
    actual=evaluate(item['rules'])
    if actual['faults'] or not actual['groups']:raise RuntimeError('invalid official result')
    ok=actual['groups']==actual['passed']
    return dict(score=int(ok),label='pass' if ok else 'rules',**actual)


def main():
    stage='dependencies'
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for path in (ROOT/'lxml.zip',ROOT/'pillow.zip',ROOT/'rules.zip'):
                with zipfile.ZipFile(path) as z:z.extractall(root)
            sys.path.insert(0,str(root))
            import lxml.etree,PIL.Image
            stage='engine'
            import officerl_rules.engine
            stage='inputs'
            rows=json.loads((ROOT/'data.json').read_bytes())
            results=[]
            for i,row in enumerate(rows):
                stage='check-'+str(i)
                folder=root/str(i);folder.mkdir()
                results.append(check(row,folder))
            return results
    except Exception as exc:
        import traceback
        return dict(stage=stage,error=type(exc).__name__,module=getattr(exc,'name',None),line=traceback.extract_tb(exc.__traceback__)[-1].lineno)


if __name__=='__main__':
    RESULT.write_text(json.dumps(main()))
