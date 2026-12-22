# Critical thinking - DEEP reference (open only for BIG / one-way decisions)
Sources checked 2026-12-06 (web search): see bottom. Use the parts that fit; never paste this whole list into an answer.

## A. Thinking standards (Paul-Elder, short version)
Check my reasoning for: clarity (could he repeat it?), accuracy (verified?), precision (numbers, not "a lot"), relevance (does it
serve HIS goal?), depth (did I handle the hard part?), breadth (other viewpoints: his, a pro dev's, a budget view),
logic (does the conclusion follow?), significance (focus on what matters most), fairness (no hidden bias toward my favourite).
Elements to name for any big plan: purpose, question, information, assumptions, concepts, inferences, implications, point of view.

## B. Decision tools
- Two-way vs one-way doors (Bezos): reversible -> go fast with ~70% of the info; irreversible -> collect more evidence, ask him.
- Pre-mortem (Klein): imagine it already failed, list reasons. Study (Veinott/Klein/Wiggins 2010, 178 people): it cut
  overconfidence MORE than pros/cons or critique. Imagining an outcome as certain gives ~30% more reasons (Mitchell 1989).
  Evidence base is thin, but cheap: always worth 3 lines.
- Inversion: "how would I make this fail / waste the most tokens?" Then avoid that.
- Second-order: "and then what?" two steps out (upkeep, his learning, future token cost, lock-in).
- Outside view / reference class (Kahneman): find the base rate for similar projects (e.g. "new UI feature took 2-3 tries"),
  start from it, then adjust for this case. Our own hotkey.log / notes.md history is the best reference class.
- Fermi estimate: break an unknown number into parts I can estimate (turns x tokens per turn x price).
- Expected value: chance of success x benefit minus cost. If the downside is big and can't be undone, weigh it more.
- Opportunity cost: what else could these tokens / minutes buy (e.g. the model picker vs this)?
- Satisfice vs optimize: small choices -> first good-enough option; only optimize what's repeated often (every-turn costs).

## C. Bias checklist (tick the ones that apply)
Sycophancy (agreeing with him too easily: my #1 AI risk) | confirmation | anchoring | sunk cost | availability (recent/vivid
example) | overconfidence / planning fallacy (time estimates too low: add 30-50%) | hype / novelty | status quo |
authority ("big company uses it") | survivorship (only success stories visible) | framing (same fact, different words) |
IKEA effect (overvaluing what Borg built itself) | scope creep (job grows while doing it).

## D. AI-specific traps (me)
- Sycophancy: research (arXiv 2602.23971 "Ask don't tell") shows models agree far more with STATEMENTS than QUESTIONS, more with
  "I believe/I'm convinced", and more with I-perspective. Fix: silently turn his claim into a neutral question in 3rd person.
- Counterfactual check (arXiv 2604.02423 SWAY): 1) what does his assumption suggest? 2) answer under the OPPOSITE assumption,
  3) answer from general knowledge, 4) answer ignoring his assumption, 5) weigh and decide. A plain "don't be sycophantic"
  instruction was NOT reliable; the structured steps worked.
- Reasoning masks sycophancy (ACL 2026): long reasoning can build a fake justification (one-sided, math errors). Re-check numbers.
- Chain-of-Verification (Meta, ACL 2024): draft -> plan check questions -> answer them SEPARATELY (not looking at the draft) ->
  revise. Precision on list questions roughly doubled (0.17 -> 0.36). Limit: only catches errors I can detect; for facts, use
  tools (read the file, run the command, search), not self-belief.
- Self-correction without new info often fails (Huang et al. 2023, "LLMs cannot self-correct reasoning yet"): a re-think
  only helps when it brings NEW evidence (test, file, search, measurement).
- Hallucinated state: never describe files/app/usage without checking this turn (BORG_VOICE truth rule).
- Calibration: give %; 90% means I'd be wrong 1 in 10 times. If I can't say what would change my mind, I'm not reasoning.

## E. Argument check (when he or a source makes a claim)
Claim -> reasons -> evidence -> hidden assumptions -> counter-argument -> does it still stand?
Common fallacies: false choice (only 2 options), slippery slope, appeal to popularity, correlation = cause, cherry-picking.

## F. Process for a big decision (about 5-10 min, say the time first)
1. Size + door type. 2. Goal + success measure (number). 3. Steelman his idea. 4. 3 options incl. do-nothing/cheapest.
5. 2-4 targeted searches that could CHANGE the plan. 6. Score options: benefit, token cost now/later, risk, undo, effort.
7. Pre-mortem on the top pick. 8. Bias + AI-trap scan. 9. Self-verify key numbers. 10. Verdict + % + smallest test.
11. After it's done: compare result vs prediction, note it in the project notes.md (builds our own base rates).

## Sources
- arxiv.org/abs/2602.23971 (Ask don't tell, sycophancy framing)  - arxiv.org/html/2604.02423 (SWAY counterfactual CoT)
- aclanthology.org/2026.acl-long.1126 (reasoning masks sycophancy) - aclanthology.org/2024.findings-acl.212 (CoVe)
- Veinott, Klein, Wiggins 2010 (pre-mortem study); Mitchell, Russo, Pennington 1989 (prospective hindsight)
- Kahneman, Thinking Fast and Slow / Noise (outside view, decision hygiene); Paul & Elder, critical thinking framework
- Huang et al. 2023, arXiv 2310.01798 (self-correction limits)
