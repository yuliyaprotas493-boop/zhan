"""意图保真/证据/独审判定。接线：总集成者在候选提交前调 evaluate()，
deliverable 才放行交付，DeliveryLedger 防重复交付；user_signed 由用户签收动作置入。"""
from .core import Candidate, DeliveryLedger, Evidence, GoalVersion, Review, evaluate, independence

__all__ = ["Candidate", "DeliveryLedger", "Evidence", "GoalVersion", "Review", "evaluate", "independence"]
