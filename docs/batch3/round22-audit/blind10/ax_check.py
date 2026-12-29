"""Independently read the Chromium accessibility tree, no speech synthesizer."""
from localui import session,sys
with session(sys.argv[1]) as page:
    page.get_by_label("菜单与对话").click()
    names=["深色","暖纸","浅色"]
    for option in names:
        page.get_by_text(option,exact=True).first.click()
        page.wait_for_timeout(400)
        print("Chosen",option)
        session=page.context.new_cdp_session(page)
        nodes=session.send("Accessibility.getFullAXTree")["nodes"]
        for n in nodes:
            role=n.get("role",{}).get("value")
            name=n.get("name",{}).get("value","")
            if not n["ignored"] and any(t in name for t in names):
                print(role,name,n.get("description",{}).get("value"),{p["name"]:p["value"].get("value") for p in n.get("properties",[])})
        session.detach()
