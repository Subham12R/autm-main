"""Autm learns from you: the decision log and taught workflows become Laya training data.

data.py      examples from the decision log, taught workflows, and a replay set
adapters.py  versioned head weights (laya-adapters/vN.safetensors) and the current pointer
train.py     MLX trainer: frozen encoder, fine-tunes the decision head; keeps only improvements
jobs.py      runs the trainer in a subprocess and hot-swaps the result into LayaDecider
workflow.py  taught workflows (skills/<name>.yaml) and running them through the actor
author.py    Gemma names the skill, writes the workflow and the synthetic training data
teach.py     the "learn this" session: record -> author -> train
"""
