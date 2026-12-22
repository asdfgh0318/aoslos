export const meta = {
  name: 'aoslos-comms-build',
  description: 'Build the Aoslos communications mode (find, fetch, speech, Morse, packets, page feed) and the coverage gap map, then verify each piece',
  phases: [
    { title: 'Build', detail: 'six builders, each in its own worktree', model: 'sonnet' },
    { title: 'Verify', detail: 'one reviewer per piece runs the tests and tries to break it', model: 'sonnet' },
  ],
}
// UNTESTED DRAFT written 22 Dec 2026. Before running: do the Scout step from PLAN.md in the main
// session and pass its result as args: { repo: '/abs/path/to/aoslos', scout: '<what the scout found>' }.
const REPO = args.repo
const COMMON = `Repository: ${REPO} (project Aoslos). Read PLAN.md ("Communications mode") and research/00-synthesis.md first; research/05-uplink-messages.md for the legal limits.
Scout findings from the main session: ${args.scout}
Rules: Python 3.12, standard library plus numpy/scipy unless stated; the SatNOGS token is read from ~/.config/aoslos/satnogs_token and never printed or committed; every network result is cached on disk and never fetched twice; at most 30 SatNOGS API requests in your whole run; no callsign-to-person lookups; nothing from distress beacons. Write tests next to the code and run them. Commit on your worktree branch with a clear message. Final text: what you built, the exact test commands and their real output, and what does not work.`
const PIECES = [
  { key: 'find-fetch', task: 'comms/find.py and comms/fetch.py: list voice and Morse transmitters from web/data/snapshot.json, poll good observations for them, download each audio file once into data/audio/ (git-ignored). Output data/comms/observations.json.' },
  { key: 'speech', task: 'comms/speech.py: transcribe an .ogg with faster-whisper (model small, CPU, voice-activity filter), return segments with offsets, language and confidence, dropping low-confidence segments. Create the venv with uv. Test on the audio files the scout listed.' },
  { key: 'morse', task: 'comms/morse.py: decode Morse from audio (tone detection, envelope, timing clustering, speed estimate). Tests: synthetic Morse at 10/15/20/25 wpm with noise; then real CW beacon recordings from the scout list where the expected callsign is known.' },
  { key: 'packets', task: 'comms/packets.py: turn SatNOGS demoddata frames for AX.25/APRS transmitters into readable source, destination and text; then APRS-IS read-only with a filter for satellite digipeaters. comms/callsigns.py: extract callsign-shaped tokens, no lookups.' },
  { key: 'page', task: 'web/: a "Communications" feed and pop-ups at the receiving station with a line to the satellite, reading web/data/comms.json (define the format in comms/FORMAT.md and ship a fixture). Label machine transcripts as such and show confidence. The browser must not call SatNOGS. Test with puppeteer-core and the system Chromium.' },
  { key: 'gap-map', task: 'web/: replace the coverage circles with a computed map of where a new station would add the most pass time for a 550 km orbit, given the active stations. Explain the method in a comment and test the maths on a two-station toy case.' },
]
const results = await pipeline(
  PIECES,
  (p) => agent(`${COMMON}\n\nYOUR PIECE (${p.key}): ${p.task}`, { label: `build:${p.key}`, phase: 'Build', model: 'sonnet', isolation: 'worktree' }),
  (report, p) => agent(`${COMMON}\n\nYou are reviewing the piece "${p.key}". The builder reported:\n${report}\n\nFind its branch (git worktree list, git branch -a), run its tests yourself, then try to break it with inputs the tests do not cover. Do not fix anything. Return: tests pass or fail with output, each defect with a way to reproduce it, and whether it is ready to merge.`,
    { label: `verify:${p.key}`, phase: 'Verify', model: 'sonnet' }).then((review) => ({ piece: p.key, report, review })),
)
return results.filter(Boolean)
