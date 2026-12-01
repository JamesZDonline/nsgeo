### Task 10: The guide, the README and the walkthrough page

**Files:**
- Modify:
  - `docs/guide/getting-started.md`: a "Trimming traces" section after the Profile panel, in the
    guide's own plain style. It says what spin filler is, how to turn on Trim traces, read the
    outlines, use Trim, Keep and Undo and drag, what leaves where (the spec §5 table in words), and
    the field tip (wait about 15 s at each end of a carry; mark set-down and spin end).
  - `README.md`: the roadmap entry for M17c Plan C.
- Create: the walkthrough checks, per the SDD convention, from the spec §9's walkthrough list.

- [ ] **Step 1:** Write the guide section and the README row. No internal names.
- [ ] **Step 2:** Run the lint command. Then run core+pure once, and every QGIS file touched by Tasks
  3–9 with their `-m real_data` tier.
- [ ] **Step 3: Commit.** `docs(trim): the guide's Trimming traces section and the roadmap (#241)`
