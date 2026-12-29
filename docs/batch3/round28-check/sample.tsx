import { createRoot } from "react-dom/client";
import { MemberDirectory } from "./src/stage-e-genui/v9/MemberDirectory";
import { DevelopmentDetails, ChangeFiles } from "./src/stage-e-genui/v9/DevelopmentDetails";
import "./src/stage-e-genui/v9/styles/prototype-v9.css";

const root = createRoot(document.getElementById("app")!);
const banner = <b style={{background:"#fff2ad", color:"#331100", fontSize:14, padding:4}}>只读测试样本 · 无现场连接</b>;
const t = window as any;
t.opens = [];
t.mountProfile = (profile: any) => {
  t.profile = profile;
  const client = {
    profile: async (id: string) => {
      if (id !== profile.id) throw Error("wrong member");
      return t.profile;
    },
    change: () => { throw Error("unexpected management request"); },
    directory: () => { throw Error("unexpected directory request"); },
  };
  root.render(<div className="mv9-app" data-mode="drawer">
    <div className="scrim"><aside className="drawer">{banner}
      <MemberDirectory initialId={profile.id} client={client as any} back={()=>{}}
        open={gid => t.opens.push(gid)} />
    </aside></div></div>);
};
t.mountChange = (change: any, view: any) => {
  root.render(<div className="mv9-app" style={{overflow:"auto", padding:16, boxSizing:"border-box"}}>{banner}
    <DevelopmentDetails change={change} />
    {view && <ChangeFiles view={{...view, development:change}} />}
  </div>);
};
