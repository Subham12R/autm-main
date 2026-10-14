"""Autm learns from you: taught workflows, and the benchmarks that check Clef's picks.

workflow.py   taught workflows (skills/<name>.yaml) and running them through the actor
author.py     Gemma names the skill and writes the workflow from a recording
teach.py      the "learn this" session: record -> author -> save
store.py      the Skill Store's ready-made workflows
review.py     review a test session; flagged requests become labels (labels/*.jsonl)
benchmark.py  tool picking (rules, Clef, Gemma, the whole loop) against phrasings and your labels
flows.py      complete flows through the agent loop, scored by what ran
tool_data.py / notch_data.py  how people ask for each tool (train / held-out phrasings)
"""
