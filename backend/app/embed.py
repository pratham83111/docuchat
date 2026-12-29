from functools import lru_cache

from fastembed import TextEmbedding

from .config import settings


@lru_cache(maxsize=1)
def _model() -> TextEmbedding:
    return TextEmbedding(model_name=settings.embed_model)


def embed_texts(texts: list[str]) -> list[list[float]]:
    return [v.tolist() for v in _model().embed(texts, batch_size=2)]


def embed_query(query: str) -> list[float]:
    return next(iter(_model().query_embed(query))).tolist()
