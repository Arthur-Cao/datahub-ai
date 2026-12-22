"""Dataset recommendations (Phase 7): rule-based + item-item CF hybrid, offline evaluation, batch generation."""

from .evaluation import EvaluationReport, evaluate, precision_recall_at_k
from .model import STRATEGIES, Context, Recommendation, build_context, cosine_similarity, recommend, score_matrix
from .store import DEFAULT_K, GenerateReport, generate_recommendations, load_inputs, run_evaluation

__all__ = ["DEFAULT_K", "STRATEGIES", "Context", "EvaluationReport", "GenerateReport", "Recommendation",
           "build_context", "cosine_similarity", "evaluate", "generate_recommendations", "load_inputs",
           "precision_recall_at_k", "recommend", "run_evaluation", "score_matrix"]
