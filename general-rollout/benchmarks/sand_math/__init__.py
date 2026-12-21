"""SAND-Math single-answer subset using the same verification as DeepMath."""

from ..deepmath import clean_answer, dependencies, prepare, score_answer

dependencies = (*dependencies, "deepmath/__init__.py")
