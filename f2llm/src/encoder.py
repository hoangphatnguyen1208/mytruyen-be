"""F2LLM-v2-80M CPU inference, using the final EOS representation."""
import hashlib
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

INSTRUCTION = "Instruct: Given a description in Vietnamese, retrieve the novel whose plot matches the description.\nQuery: "


class Encoder:
    def __init__(self, directory, threads=1):
        directory = Path(directory)
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.tokenizer.enable_truncation(max_length=3072)
        options = ort.SessionOptions()
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(directory / "model.onnx"), options,
                                            providers=["CPUExecutionProvider"])

    def batch(self, seqs):
        length = max(map(len, seqs))
        ids = np.full((len(seqs), length), 151643, dtype=np.int64)
        mask = np.zeros_like(ids)
        for i, seq in enumerate(seqs):
            if seq[-1] != 151645:
                raise ValueError("Tokenizer did not append EOS")
            ids[i, :len(seq)] = seq
            mask[i, :len(seq)] = 1
        hidden = self.session.run(["last_hidden_state"], {"input_ids": ids, "attention_mask": mask,
                                  "position_ids": np.maximum(mask.cumsum(1) - 1, 0)})[0]
        pooled = hidden[np.arange(len(seqs)), mask.sum(1) - 1]
        vectors = pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)
        if not np.isfinite(vectors).all() or vectors.shape != (len(seqs), 320):
            raise ValueError("Invalid embedding")
        return vectors

    def text(self, value):
        return self.batch([self.tokenizer.encode(value).ids])[0]


def fingerprint(text):
    return hashlib.md5(text.encode("utf-8"), usedforsecurity=False).hexdigest()
