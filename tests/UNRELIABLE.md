# Tests known to be unreliable

Tests and installed-app checks that have failed now and then on code that was not wrong, or whose cause is not yet
found. `python scripts/main_status.py` reads this list and marks a failure of one of them, so a failure here is told
apart from a new one at a glance. Being on the list excuses nothing: a failure still turns its job red (a browser test
gets one rerun in a fresh process, see "Keeping main green" in the README), and each entry is a fault to fix, in the
app or in the test. Remove an entry in the commit that fixes it.

One line each: "- `file::test name` (where it failed): what is known". A browser test's engine in brackets is not part
of the name. A check of an installed-app script is named by its file and the check's text.

- `tests/e2e/test_stop_answer_e2e.py::test_stop_a_library_answer_keeps_the_live_session`: (Linux, the runs of everything on 0063388 and a23f666) the next question was answered by another agent process after a stop. One cause fixed in 68814a7 (app); the second is NOT FOUND (170 loaded runs on a Mac passed). An open app fault: its failure message names the processes, turns, stops and the server's reasons for replacing a session. Read it; never excuse it as a flake.
- `tests/windows_installed.py::its own window is there, and greets you`: (windows-11-arm, four times, last push build 48581350165) a window titled research brain exists but is not visible for 30 s, window.log empty; later checks in the same job passed. Cause not found.
- `tests/e2e/test_compact_e2e.py::test_at_the_hard_limit_the_question_waits_for_your_choice`: (WebKit, once on a Mac in the full suite) "Send anyway" not answered. Cause not found.
- `tests/test_scale.py::test_latency_at_2000_notes`: (once on a Mac in the full suite: 41 ms against 30) a latency limit in ms, measures the machine as well as the app.
- `tests/e2e/test_viewer_keeps_server_e2e.py::test_a_viewer_keeps_the_server_after_the_window_closes_and_finds_it_again_after_a_restart`: asks /api/viewers with a 2 s HTTP timeout, short for a loaded machine. Not yet seen failing on CI for that reason.
- `tests/e2e/test_extension_e2e.py::test_annotate_survives_rewrites_and_handles_nesting_dark_pages_and_keys`: (Windows, the run of everything on 4b03353, attempt 1) "assert [] == ['fast gyration']": the highlight was not found after a rewrite. Passed on the rerun. Cause not found.
- `tests/e2e/test_slides_present_e2e.py::test_the_narrowest_toolbar_keeps_the_presenter_view_in_the_export_menu`: (Linux WebKit, the release run of 2.8.21, attempt 1) "Locator expected to be visible". Passed on the rerun. Cause not found.
