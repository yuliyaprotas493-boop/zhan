"""Additional Chromium controls and a separate synthetic, offline React rendering comparison."""
import subprocess
from localui import session, expect

# Keep the signed narrow-screen tests used by both published prompts intact.
test = subprocess.run(['python', '-Bu', 'extra.py', 'blank40'])
assert not test.returncode
for kit in ('../zhan-local','zhan-local'):
    with session(kit) as p:
        def button(label):
            return p.get_by_role('button',name=label,exact=True)
        expect(button('说说我的想法')).to_be_visible()
        p.set_viewport_size(dict(width=360,height=740))
        writes=[]
        p.on('request', lambda req: writes.append(req.method) if req.method not in ('GET','HEAD','OPTIONS') else None)
        p.on('pageerror', lambda err: writes.append('error'))
        area=p.get_by_role('main')
        snapshot=[]
        for name in ('成果', '裁决', '任务'):
            button('打开快捷轮盘').tap()
            button(name).tap()
            p.wait_for_timeout(750)
            title=p.get_by_role('heading',level=1).first.inner_text()
            if name=='成果':
                expect(area).to_contain_text('当前没有可查看的成果')
                expect(area.get_by_role('button',name='回到任务')).to_be_in_viewport()
            if name=='任务':
                expect(button('说说我的想法')).to_be_visible()
            row=[name,title,area.inner_text(),area.get_by_role('button').all_inner_texts()]
            print('Live mobile kit',kit,repr(row))
            snapshot.append(row)
        assert not writes
        if kit=='../zhan-local':
            original=snapshot
        else:
            assert snapshot==original
            button('打开快捷轮盘').tap()
            button('成果').tap()
            area.get_by_role('button',name='回到任务').tap()
            expect(button('说说我的想法')).to_be_visible()
            assert not writes
            print('Other live views matched original. No writes or page errors.')

# Static rendering of application code using made-up, local-only props.
# No project, API, model, live receipt, or signed delivery is involved here.
program=r"""
const ts = require("typescript"), fs = require("fs"), React = require("react");
const {renderToStaticMarkup} = require("react-dom/server");
const {strict:assert} = require("node:assert");
const {createHash} = require("node:crypto");
for (const ext of [".ts", ".tsx"]) {
    require.extensions[ext] = (mod, file) => {
        const result=ts.transpileModule(fs.readFileSync(file,"utf8"), {
            fileName:file, compilerOptions:{target:ts.ScriptTarget.ES2022, jsx:ts.JsxEmit.ReactJSX, module:ts.ModuleKind.CommonJS}
        });
        mod._compile(result.outputText,file)
    };
}
const base=require("../base/src/stage-e-genui/v9/SpaceViews.tsx").SpaceViews;
const changed=require("./src/stage-e-genui/v9/SpaceViews.tsx").SpaceViews;
const fixtures=[{id:"sampleA",title:"离线测试项甲",summary:"组件测试说明甲"},{id:"sampleB",title:"离线测试项乙",summary:"组件测试说明乙"}];
for (const space of ["global","deliverables"]) {
    for(const count of [1,2]) for(const active of [null,...fixtures.slice(0,count).map(row=>row.id)]) {
        const props={m:{space, adapted:{isLiveBackend:true}, approved:true, deliverables:fixtures.slice(0,count), tasks:[], expandedId:active}};
        const old=renderToStaticMarkup(React.createElement(base,props));
        const next=renderToStaticMarkup(React.createElement(changed,props));
        assert.equal(old,next);
        for(const row of fixtures.slice(0,count)) {
            assert(next.includes(row.title));
            assert.equal(next.includes(row.summary),active===row.id);
        }
        console.log("Synthetic React control",space,count,active,createHash("sha256").update(next).digest("hex"),"identical");
    }
}
"""
subprocess.run(['node','-e',program],check=True)
print('PASS')
