# Wavelength beside the velocity, from the line's own spectrum

Status: designed with the owner, 2026-12-11 ("yes, go ahead with whole line"). A small change:
one read-out on the Profile panel. Branch `nsgeo-wavelength`, issue #315.

## Why

The smallest thing a radargram resolves is, as a rule of thumb, about half a wavelength. The owner
wants the wavelength in metres beside the velocity on the Profile panel, as a ready yardstick while
interpreting.

λ = v / f. The velocity is already on the panel. For the frequency, the owner chose to **measure
it from the line's own spectrum, after processing**, rather than use the antenna's rated
frequency. The data's frequency is what decides resolution, and a bandpass changes what is
visible, so λ should move when the processing does. The antenna's rated frequency never has to be
known.

## What it does

1. **Where it shows.** The velocity label in the profile toolbar gains a wavelength, right after
   the velocity and before its source: `v = 0.100 m/ns · λ 0.33 m (Grid G2)`, or
   `RDP = 9.0 · λ 0.33 m (Grid G2)`. λ is always in metres, to two decimals, whichever quantity
   the label is set to (#289). It uses the velocity the label already shows:
   `VelocityModel.surface_velocity`, so the top layer's for a layered model.
2. **The frequency.** The peak of the line's average amplitude spectrum over the whole record:
   `nsgeo.spectrum.trace_spectra` (the Spectrum view's own maths, #34), averaged over traces with
   finite spectra, and the frequency of its highest row.
3. **Which data.** The line's processing stack, run up to just before the first enabled **gain**
   step (`gain_agc`, `gain_parametric`, `gain_curve`) or **amplitude** step (`amp_abs`,
   `amp_square`, `amp_envelope`). The whole stack when it has none of these.
   - Gain only rescales a trace over time; it does not change the frequencies its reflections
     carry. On the owner's lines it lifts the deep part of the record, which holds interference at
     about 185 MHz (176–198 MHz, probably a TV broadcast), until that is the peak: whole-record
     peak 185 MHz with AGC, 330–400 MHz without.
   - An amplitude step's output is no longer the wave (an envelope has a much lower frequency).
   - Steps after the first gain or amplitude step do not count, e.g. a bandpass placed after AGC.
     The owner accepted this: it keeps the measurement to an output the stack already holds.
   - It is the stack's result, not what the profile happens to show. The Difference view, Time
     zero's full-depth view and the Spectrum view do not change it.
4. **The tooltip** gives the frequency and the owner's rule:
   `Dominant frequency 330 MHz (whole line, before gain). Smallest you can resolve ≈ λ/2 = 0.17 m`.
   It sits with the label's existing tooltip text (its whole text and "Click to show velocity or
   relative permittivity (RDP)").
5. **When it updates.** When the line, its velocity or its processing changes; never on pan or
   zoom.
6. **No λ** (the label reads as today) when:
   - the line has no velocity (the label is empty today, so it stays empty);
   - a cut is showing (the Spectrum view is for lines only);
   - no trace has a finite spectrum, or a step it measures (one before the first gain or
     amplitude step) refuses to run. The profile reports the refusal itself.

## Cost

Measured on the largest local line (FILE__029, 512 samples × 1,853 traces): about 45 ms and
8 MB held briefly for the spectra. The data before gain is already in memory: `StepStack` keeps
every step's output (`intermediate(i)`), so nothing is processed again. The owner asked that it not
be heavy; this is why it runs only on the changes in item 5.

## Approaches considered

- **Where the frequency comes from.**
  - The antenna's rated frequency, read from the file where it can be ("NNN MHz", pulseEKKO's
    `FREQ=`, a short table of models such as HS350 → 350), with a box to correct it. The owner's
    GSSI files only name the antenna (all 130 local lines are `HS350US`). The rated frequency
    makes resolution look better than it is.
  - Typed once per site. Nothing to guess, but wrong for a site that mixes antennas.
  - **Measured from the line's spectrum. Chosen**: it follows the processing and needs no antenna
    knowledge.
- **Which part of the record.**
  - What is on screen, recomputed as the view pans and zooms. It follows depth (on the owner's
    lines the peak falls from about 380 MHz at 0–30 ns to about 300 MHz at 5–40 ns). But the
    number would jitter as you pan, jump to the 185 MHz interference when zoomed deep, and be
    shaky in a view a few ns tall. The owner judged a constantly changing number distracting.
  - **The whole line, before gain. Chosen**: one steady number per line and processing. Its known
    weakness: it is mostly the shallow part's frequency, so at depth λ is longer than shown
    (about 25% on the owner's lines).
- **Where λ sits in the label** (chosen 2026-12-11 from renders of the real panel). The label is
  the toolbar's last widget and is cut from the right with "…" when the panel is narrow.
  - At the end, after the source: λ is the first thing cut. It needs about 1300 px of panel width.
  - **Right after the velocity, before the source. Chosen**: the source name is cut first, and λ
    stays whole down to about 1130 px. Below about 1020 px the velocity itself is already cut
    today, whatever the order.
- **Peak or centroid.** The power-weighted centroid was steadier between lines but sat 10–100 MHz
  above the peak, and above what a geophysicist reads off a spectrum as the dominant frequency.
  The peak was in the design the owner approved.

## Not in this change

- The antenna's rated frequency, anywhere.
- λ by depth or for what is on screen. A later option, if the owner misses it: measure over the
  slice band (#131) instead of the whole line, so it changes only when the slice moves.
- λ on the Map panel, slices or cuts.

## Left to the builder

- The peak is the highest row of the plain average spectrum, unsmoothed. Rows are 4–5 MHz apart on
  the owner's lines, well under what two decimals of λ can show.
- No rows are excluded: `trace_spectra` already removes each trace's mean. A peak in the first row
  (0 MHz) gives no λ rather than an infinite one.
- Where the core function lives (beside `nsgeo.spectrum`, pure and tested there) and how the dock
  calls it, following how the label's velocity is refreshed (`ProfileDock._refresh_velocity`) and
  how a previewed line's stack is fetched without being kept (`stack_for(key, insert=False)`).
- A multi-channel line uses the channel on show.
