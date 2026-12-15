# Wavelength beside the velocity, from the line's own spectrum

Status: designed with the owner, 2026-12-11 ("yes, go ahead with whole line"); revised the same
day after the walkthrough ("yes, switch to raw + bandpass centroid"). A small change: one
read-out on the Profile panel. Branch `nsgeo-wavelength`, issue #315.

## Why

The smallest thing a radargram resolves is, as a rule of thumb, about half a wavelength. The owner
wants the wavelength in metres beside the velocity on the Profile panel, as a ready yardstick while
interpreting: "not really looking for high precision here, more vague ballpark/back of the envelope
estimates of what I expect to be able to see/not see (though of course the better the estimate the
better)".

λ = v / f. The velocity is already on the panel. For the frequency, the owner chose to **measure
it from the line itself** rather than use the antenna's rated frequency, so the antenna never has
to be known, and so that a bandpass, which changes what is visible, moves λ.

## What it does

1. **Where it shows.** The velocity label in the profile toolbar gains a wavelength, right after
   the velocity and before its source: `v = 0.080 m/ns · λ 0.21 m (Grid G2)`, or
   `RDP = 14.0 · λ 0.21 m (Grid G2)`. λ is always in metres, to two decimals, whichever quantity
   the label is set to (#289). It uses the velocity the label already shows:
   `VelocityModel.surface_velocity`, so the top layer's for a layered model.
2. **The frequency.** The centre of the line's average amplitude spectrum: the amplitude-weighted
   mean frequency of `nsgeo.spectrum.trace_spectra` (the Spectrum view's own maths, #34),
   averaged over the traces with finite spectra, leaving out everything below 50 MHz.
3. **Which data.** The line's **raw record, put through its enabled Bandpass steps and nothing
   else**, in their order. The goal is "the radar waves in the ground": the raw record is
   dominated by the pulse the antenna puts into this ground, and a bandpass changes which of
   those frequencies the picture can show. The other steps do not change which wavelengths
   exist; they remove arrivals or rescale them.
   - A bandpass counts wherever it sits in the list.
   - Time zero, dewow, background removal, the time cutoff, the gains and the amplitude steps do
     not count, and editing them does not measure again.
   - It is not what the profile happens to show: the Difference view, Time zero's full-depth view
     and the Spectrum view do not change it.
4. **The tooltip** gives the frequency, what it was measured on, and the owner's rule with its
   depth caveat:
   `Centre frequency 360 MHz (raw record + bandpass). Smallest you can resolve ≈ λ/2 = 0.10 m, a
   little more at depth`, or `(raw record)` without a bandpass. Reflections from depth come back
   somewhat lower in frequency, because the ground absorbs high frequencies first. It sits with
   the label's existing tooltip text (its whole text and "Click to show velocity or relative
   permittivity (RDP)").
5. **When it updates.** When the line, its velocity, its raw record or its bandpasses change;
   never on pan or zoom.
6. **No λ** (the label reads as today) when:
   - the line has no velocity (the label is empty today, so it stays empty);
   - a cut is showing (the Spectrum view is for lines only);
   - no trace has a finite spectrum, or a bandpass refuses to run. The profile reports the
     refusal itself.

## Cost

One spectrum of the line, about 45 ms and 8 MB held briefly on the largest local line (FILE__029,
512 samples × 1,853 traces), plus running its bandpasses on the raw record. It is kept against the
raw record and the bandpasses' settings, so it is taken again only when one of them changes. The
owner asked that it not be heavy.

## Approaches considered

- **Where the frequency comes from.**
  - The antenna's rated frequency, read from the file where it can be ("NNN MHz", pulseEKKO's
    `FREQ=`, a short table of models such as HS350 → 350), with a box to correct it. The owner's
    GSSI files only name the antenna (all 130 local lines are `HS350US`).
  - Typed once per site. Nothing to guess, but wrong for a site that mixes antennas.
  - **Measured from the line. Chosen**: it needs no antenna knowledge and follows the bandpass.
- **Which part of the record.**
  - What is on screen, recomputed as the view pans and zooms. The number would jitter as you pan
    and be shaky in a view a few ns tall. The owner judged a constantly changing number
    distracting.
  - **The whole line. Chosen**: one steady number per line.
- **Which data** (revised after the walkthrough).
  - First built: the processed stack, up to the first gain or amplitude step, at the spectrum's
    peak. The walkthrough failed it: the number moved too much between lines. On Sunnyside Grid 1
    (40 lines, the owner's own processing) background removal leaves reflections and noise with a
    flat-topped spectrum of two near-equal humps (about 280 and 400 MHz), so the peak hopped by
    about 120 MHz between neighbouring lines, and its centre read above the antenna's 350 MHz
    because noise is spread evenly across frequencies.
  - **The raw record through its bandpasses, at the centre. Chosen.** Over 120 raw lines of five
    surveys from a 350 MHz antenna the centre is 356–405 MHz, ±10–20 within a survey, and a
    100–400 MHz bandpass moves it to about 290. The raw peak (262–298 MHz) is as steady but hardly
    moves with a bandpass; the power-weighted centre (286–350 MHz) was the other candidate.
- **Where λ sits in the label** (chosen 2026-12-11 from renders of the real panel). The label is
  the toolbar's last widget and is cut from the right with "…" when the panel is narrow.
  - At the end, after the source: λ is the first thing cut. It needs about 1300 px of panel width.
  - **Right after the velocity, before the source. Chosen**: the source name is cut first, and λ
    stays whole down to about 1130 px. Below about 1020 px the velocity itself is already cut
    today, whatever the order. Passed at the walkthrough.

## Not in this change

- The antenna's rated frequency, anywhere.
- λ by depth or for what is on screen. A later option, if the owner misses it: measure over the
  slice band (#131) instead of the whole line, so it changes only when the slice moves.
- λ on the Map panel, slices or cuts.
- A mark for the centre frequency in the Spectrum view.

## Left to the builder

- The 50 MHz floor keeps a slow drift ("wow", which Dewow removes) in a raw record from dragging
  the centre down. On the local raw lines it changes the centre by under 1 MHz; a 100 MHz antenna
  reads about 5% high because of it.
- Where the core function lives (beside `nsgeo.spectrum`, pure and tested there) and how the dock
  calls it, following how the label's velocity is refreshed (`ProfileDock._refresh_velocity`) and
  how a previewed line's stack is fetched without being kept (`stack_for(key, insert=False)`).
- A multi-channel line uses the channel on show.
