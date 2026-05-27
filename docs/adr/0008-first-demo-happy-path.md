# Prove the first learning node loop before broadening features

v0.1 demonstrates value through one complete learning loop: create a learning session, collect profiling answers, run the short diagnosis, generate a student profile, plan a learning path, generate the first learning pack, collect practice and minimal code-lab evidence, produce mistake analysis, collect node feedback, and update the profile. This keeps the demo focused on the core personalized learning claim while still proving active output, code-level learning evidence, and error-mode attribution.

The first learning pack includes personalized_note, knowledge_card, practice_quiz, and code_lab. mistake_analysis is generated after practice or code evidence exists, not pre-generated before the student has answered.

For v0.1, code_lab is accepted only when it meets these entry conditions: multi-line code input, persisted raw student code, at least three test cases including mutation-style edge cases, predefined error-mode tags, separate style hints for passing-but-non-expected implementations, and sourceRefs that point both to an algorithm-spec node and matching explanation nodes in the structured knowledge base.

The first happy path cannot enter full implementation or pass acceptance unless at least one complete code_lab prototype proves the full chain: submit code, judge against all test cases, produce `errorModeTags` and `styleHints`, persist the raw code submission, and update the student profile through the profile analysis agent.
