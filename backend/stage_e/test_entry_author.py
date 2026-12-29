"""Fixed syntax fixtures, not a model execution or approval."""
from unittest import TestCase
from unittest.mock import Mock, patch

from . import entry_author as entry
from .local_author import propose
from .test_edit_transition import SAMPLE


class OpenEditor(TestCase):
    def setUp(self):
        self.title = "我选「调整架位」后能直接在原编号前面打字吗？"
        self.files = {"layout/Tray.tsx":SAMPLE}
        self.decision = dict(operation=entry._FOCUS, understanding="打开后直接输入。")
        self.design = dict(locations=entry._HERE, rationale="要在文字前插入，不改现有内容。",
                           acceptance=["打开后能直接输入。","编辑时可以移动位置。"])
        self.action = dict(edits="插在现有文字开头")

    def test_linked_editor_and_earlier_protocol(self):
        infer = Mock(side_effect=[self.decision,self.design,self.action])
        result = propose(self.title,self.files,infer,version=20)
        self.assertEqual(result["preflight"],"clean")
        self.assertEqual(result["selection"]["editor"]["component"],"Tray")
        self.assertEqual(infer.call_count,3)
        self.assertEqual(len(result["edits"]),2)
        updated = SAMPLE
        for item in result["edits"]:
            self.assertEqual(item["path"],"layout/Tray.tsx")
            updated = updated.replace(item["old"],item["new"])
        self.assertIn("function focusOnOpen(field: HTMLInputElement | null)",updated)
        self.assertIn('📚</span>{step === "file" && <input ref={step === "file" ? focusOnOpen : undefined}',updated)
        self.assertIn("field.setSelectionRange(0, 0)",updated)
        self.assertEqual(updated.count("field.focus();"),1)
        self.assertEqual(updated.count("ev.currentTarget.value"),1)
        self.assertEqual(updated.count("swap("),SAMPLE.count("swap("))
        with patch("stage_e.edit_transition.targets",side_effect=AssertionError("new path")):
            with patch("stage_e.guided_author.plan",return_value="old"):
                self.assertEqual(propose(self.title,self.files,None,version=19),"old")
        again = Mock(side_effect=[self.decision,self.design,self.action])
        with self.assertRaisesRegex(ValueError,"没有差异"):
            propose(self.title,self.files,again,version=20,feedback="还不能在前面打字。",previous=result)

    def test_source_binding_and_plain_jsx(self):
        from .edit_transition import targets
        js = SAMPLE.replace("\n","\r\n")
        files = {"controls.jsx":"const focusOnOpen = 0;\r\n"+js}
        row, = targets(files,"调整架位")
        anchors = entry._anchors(row,files)
        for target, literal in entry._POSITIONS.items():
            edit,control = entry._place(row,files,target,anchors)
            self.assertIn("function focusOnOpen1(field)",edit["new"])
            self.assertNotIn("HTMLInputElement",edit["new"])
            self.assertNotIn("\n",edit["new"].replace("\r\n",""))
            self.assertIn(" ? focusOnOpen1 : undefined}",control["new"])
            if literal:
                self.assertIn("field.setSelectionRange("+literal+")",edit["new"])
            else:
                self.assertNotIn("setSelectionRange",edit["new"])
        for override in (dict(mode="unknown()"),dict(line=1),dict(component="Another"),
                         dict(tag="textarea"),dict(column=1)):
            self.assertRaises(ValueError,entry._anchors,dict(row,**override),files)
        self.assertRaises(ValueError,entry._place,row,files,"field.blur()",anchors)

    def test_missing_evidence_or_disagreement_does_not_generate_code(self):
        infer = Mock(return_value=dict(self.decision,operation="其他需求"))
        self.assertRaises(ValueError,propose,"请把“调整架位”移到左边。",self.files,infer,version=20)
        self.assertEqual(infer.call_count,1)
        infer = Mock(side_effect=[self.decision,self.design,dict(edits="field.blur()")])
        self.assertRaises(ValueError,propose,self.title,self.files,infer,version=20)
        with patch("stage_e.button_author.locate",return_value={"label":"调整架位"}):
            infer = Mock()
            self.assertRaisesRegex(ValueError,"多个",propose,self.title,self.files,infer,version=20)
            infer.assert_not_called()

    def test_observed_typing_must_preserve_what_the_design_promises(self):
        design = dict(self.design,quote="在原编号前面",preserve=entry._KEEP)
        infer = Mock(side_effect=[self.decision,design,dict(edits="乙甲")])
        result = propose(self.title,self.files,infer,version=21)
        self.assertIn("field.setSelectionRange(0, 0)",result["edits"][0]["new"])
        for supplied, last in ((design,"乙"), (dict(design,preserve=entry._REPLACE),"甲乙"),
                               (dict(design,quote="没有说过"),"乙甲"), (design,entry._SKIP)):
            draft = Mock(side_effect=[self.decision,supplied,dict(edits=last)])
            with patch("stage_e.entry_author._place",side_effect=AssertionError("wrote a change")):
                self.assertRaises(ValueError,propose,self.title,self.files,draft,version=21)
