# LexiQ — Bilingual (Arabic / French) Legal Q&A Assistant

Ask a labor-law question in Arabic or French and get the right legal article back — reliably, or an honest
refusal when the question is out of scope. A retrieval-augmented search assistant over Tunisian labor law;
a 6-member team project (ESPRIM × Tradrly, roles DS1–DS5, DS3 shared), internally named "9anoun AI"
(قانون, Arabic for "law").

My role — DS2, legal retrieval (`legal_retrieval` module): BM25 + local dense retrieval (multilingual-e5-small)
fused via RRF, a cross-encoder reranker exported to ONNX INT8, temporal filtering and an LLM-free abstention
gate, running fully offline on CPU.
