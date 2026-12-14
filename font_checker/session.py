from __future__ import annotations
from copy import deepcopy
from dataclasses import dataclass, field
import time
from .engine import Deck, LANGUAGES

@dataclass
class Session:
    deck: Deck
    filename: str
    rules: dict
    actions: dict = field(default_factory=dict)
    history: list = field(default_factory=list)
    touched: float = field(default_factory=time.monotonic)

    def snapshot(self):
        self.history.append(deepcopy(self.actions))
        self.history = self.history[-30:]

    def report(self):
        payload = self.deck.report(self.rules, self.actions)
        payload.update(filename=self.filename, can_undo=bool(self.history))
        return payload



def apply_action(session: Session, body: dict):
    op = body.get("operation")
    if op == "undo":
        if not session.history:
            raise ValueError("没有可撤销的操作。")
        session.actions = session.history.pop()
        return session.report()
    rows = {row["id"]: row for row in session.report()["rows"]}
    ids = body.get("ids", [])
    if op == "apply_all":
        mismatch_ids = [id_ for id_, row in rows.items() if row["status"] == "mismatch" and row["fixable"]]
        if not mismatch_ids:
            raise ValueError("没有符合条件的项目。")
        session.snapshot()
        seg_map = {seg.id: seg for seg in session.deck.segments}
        cjk_ids = [id_ for id_ in mismatch_ids if seg_map[id_].script in {"han", "ja", "ko"}]
        if cjk_ids:
            for id_ in cjk_ids:
                session.actions.setdefault(id_, {}).update(apply=True, retain=False)
            rows = {row["id"]: row for row in session.report()["rows"]}
        for id_ in mismatch_ids:
            if rows[id_]["status"] == "mismatch" and rows[id_]["fixable"]:
                session.actions.setdefault(id_, {}).update(apply=True, retain=False)
        return session.report()
    if op not in {"apply", "retain", "restore", "language", "set_target"}:
        raise ValueError("无效的操作。")
    if not isinstance(ids, list) or any(not isinstance(id_, str) or id_ not in rows for id_ in ids):
        raise ValueError("项目定位无效，请重新检查。")
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise ValueError("没有符合条件的项目。")
    if op == "language" and body.get("language") not in LANGUAGES:
        raise ValueError("请选择中文、日文、韩文或英文。")
    for id_ in ids:
        row = rows[id_]
        if op == "set_target" and not (row["can_set_target"] or (row["fixable"] and row["status"] == "mismatch")):
            raise ValueError("只能指定语言明确且可编辑的待处理文字。")
        if op == "apply" and (not row["fixable"] or row["status"] not in {"mismatch", "review"}):
            raise ValueError("所选项包含无法修正的项目，请先确认语言。")
        if op == "language" and not row["editable"]:
            raise ValueError("特殊符号、其他语种和动态字段暂不支持修改。")
    session.snapshot()
    for id_ in ids:
        entry = session.actions.setdefault(id_, {})
        if op == "apply":
            entry.update(apply=True, retain=False)
        elif op == "set_target":
            entry.update(apply=True, retain=False, confirm_target=rows[id_]["can_set_target"])
        elif op == "retain":
            entry.update(apply=False, retain=True)
        elif op == "restore":
            session.actions.pop(id_, None)
        else:
            entry.update(language=body["language"], apply=False, retain=False)
    return session.report()
