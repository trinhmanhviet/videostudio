# Attention control implementation plan

**Goal:** reject clearly wrong task/social attention without rejecting valid exceptions or changing old videos.
**Architecture:** a small attention contract validator shared by the sequence planner, image QA and motion paths;
versioned skill requests supply intent and observations. Preserve current bounded redraw and export policies.
**Tech stack:** Python unittest, Pillow diagnostics, the existing dedicated ChatGPT browser; no new dependencies.

The owner authorized completing the approved design autonomously. Existing dirty edits are backed up under
`data/eyeline-investigation/baseline/`; preserve them, including browser recovery and script validation work.

1. Reproduce before fixing: `python -m unittest discover -s tests -p test_attention.py -v`.
   Assert the visual cleaner retains attention fields and a camera-looking worker cannot pass on `ok=true`.
2. Implement `attention.py`: validate the finite catalog, per-person modes, reasoned alternate targets and evidence.
   Add tests for malformed IDs, duplicate/missing actors, hidden eyes, task/eye distinctions and intentional shifts.
3. Integrate `sequence_plan.py` and `scene_review.py`: enforce the modern schema, preserve fields, compute status,
   recheck contradictions once, bind caches to the semantic contract and keep uncertainty distinct from redraws.
   Test successful, unsuccessful and unavailable rechecks, context changes and image mutation during review.
4. Raise three skills to 1.2.0, inject shared rules into the actual scene-planner prompt, update the requests and
   positive staging guidance. Preserve original 1.1.0 skills as archives and pin old fixtures explicitly to them.
5. Forward intent, observations and source status through `direct_motion` and video QA, retaining old request/cache
   behavior when the capability is absent. A technical clip pass cannot approve an unresolved source image.
6. Run targeted unittest modules; then run the full Python suite once integration is stable. Investigate any failure
   against the saved baseline before attributing it to this change. Obtain an independent read-only code review.
7. Evaluate actual existing images using the real QA request and ChatGPT, save responses and computed verdicts,
   compare against independently inspected negatives and legitimate controls, and fix demonstrated misses.
8. Record exact results, residual limits and activation instructions in the final report. Keep existing Satoshi
   images, clips and output files unchanged. Do not claim GPU generation was tested unless it actually was.


Nghiệm thu hoàn tất: xem `docs/attention-control-verification-2026-12-10.md` và các artifact được liên kết.
