"""Synthetic disabled attribute on the real field. No live host or submission."""
from localui import session, expect
with session() as p:
    assert __debug__
    writes=[]
    p.on('request',lambda req:writes.append(req.method) if req.method not in ('GET','HEAD','OPTIONS') else None)
    p.get_by_role('button',name='说说我的想法').click()
    box=p.get_by_role('textbox', name='你想办成什么？')
    content='试'*1024+'🙋'
    box.fill(content)
    label=p.get_by_role('button',name='超出 1 字',exact=True)
    expect(label).to_be_visible()
    box.evaluate("e=>{e.setSelectionRange(12,18);e.disabled=true}")
    expect(box).to_be_disabled()
    label.click()
    expect(box).to_be_disabled()
    expect(box).to_have_value(content)
    assert box.evaluate('e=>[e.selectionStart,e.selectionEnd,document.activeElement===e]')==[12,18,False]
    assert not writes
    print('Synthetic field.disabled=true, enabled action ignored, selection [12, 18] unchanged, no focus or write')
    box.evaluate("e=>e.disabled=false")
    label.focus()
    p.keyboard.press('Enter')
    expect(box).to_have_value(content)
    assert box.evaluate('e=>[e.selectionStart,e.selectionEnd,document.activeElement===e]')==[1024,1026,True]
    assert not writes
    print('Enabled again, Enter selected last emoji at [1024, 1026], no write')
print('PASS')
