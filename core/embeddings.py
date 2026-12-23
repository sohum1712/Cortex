"""
core/embeddings.py — Text embeddings.

Default is all-MiniLM-L6-v2 running on ONNX Runtime (ships with ChromaDB, no
PyTorch needed). Run `python -m core.embeddings` to pre-download the model,
for example during a Docker build.
"""

from functools import cached_property, lru_cache
from pathlib import Path
from typing import List

from langchain_core.embeddings import Embeddings

from config import settings

# Small batches without ONNX's memory arena keep peak RAM around 500 MB.
BATCH_SIZE = 8


class OnnxMiniLM(Embeddings):
    def __init__(self) -> None:
        from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

        if settings.EMBED_CACHE_DIR:
            ONNXMiniLM_L6_V2.DOWNLOAD_PATH = Path(settings.EMBED_CACHE_DIR)

        class LowMemoryMiniLM(ONNXMiniLM_L6_V2):
            @cached_property
            def model(self):
                options = self.ort.SessionOptions()
                options.log_severity_level = 3
                options.enable_cpu_mem_arena = False
                options.enable_mem_pattern = False
                return self.ort.InferenceSession(
                    str(Path(self.DOWNLOAD_PATH) / self.EXTRACTED_FOLDER_NAME / "model.onnx"),
                    providers=["CPUExecutionProvider"], sess_options=options,
                )

        self._model = LowMemoryMiniLM()

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        vectors: List[List[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            batch = self._model(list(texts[start:start + BATCH_SIZE]))
            vectors += [[float(x) for x in vector] for vector in batch]
        return vectors

    def embed_query(self, text: str) -> List[float]:
        return self.embed_documents([text])[0]


@lru_cache(maxsize=1)
def get_embeddings() -> Embeddings:
    """One shared model per process."""
    if settings.EMBED_PROVIDER == "ollama":  # local development only
        from langchain_ollama import OllamaEmbeddings  # pip install langchain-ollama

        return OllamaEmbeddings(model=settings.EMBED_MODEL)
    return OnnxMiniLM()


if __name__ == "__main__":
    get_embeddings().embed_query("warm up")
    print("Embedding model ready.")
