# The tests that failed most

Written by `python scripts/failure_history.py` on 2026-12-10 from tests/failure_history.json: 458 runs of the tests and release workflows (481 run attempts, 333 job attempts with a failure), 2026-11-11 to 2026-12-10, on main, next and release tags. Do not edit: run it again.

Failures: the job attempts in which the test failed (a failure then passed on the job's rerun counts). Score: a failure of the last 7 days weighs 2, of the last 30 days 1. The full suite runs the files in this order of score, on each job first those that failed on that job (tests/suite_order.py). State: fixed (the commit in the history's "fixed" list, no failure since), intermittent (passed when its job ran it again), unreliable (listed in tests/UNRELIABLE.md) or open.

| # | test | failures | score | where (job: failures) | first | last | state |
|---|---|---|---|---|---|---|---|
| 1 | `tests/e2e/test_slides_system_e2e.py::test_what_was_measured_is_what_is_drawn` | 26 | 52 | linux 17, windows 9 | 2026-12-05 | 2026-12-10 | fixed in 2e23100 (2026-12-10) |
| 2 | `tests/e2e/test_slides_math_e2e.py::test_the_preview_draws_equations_as_maths_and_they_fit` | 20 | 40 | linux 11, windows 9 | 2026-12-05 | 2026-12-10 | fixed in a07e6a3 (2026-12-10) |
| 3 | `tests/e2e/test_stream_perf_e2e.py::test_dragging_the_chat_wider_with_a_long_chat_stays_smooth` | 19 | 36 | linux 19 | 2026-12-03 | 2026-12-10 | fixed in 0063388 (2026-12-10) |
| 4 | `tests/e2e/test_slides_math_e2e.py::test_the_outline_keeps_its_latex_when_the_deck_is_edited` | 18 | 36 | linux 9, windows 9 | 2026-12-10 | 2026-12-10 | fixed in a07e6a3 (2026-12-10) |
| 5 | `tests/test_agent_cli_adapters.py::test_antigravity_web_search_needs_normal_mode_and_is_the_one_tool` | 14 | 28 | antigravity windows 7, windows 7 | 2026-12-10 | 2026-12-10 | fixed in b66ffc3 (2026-12-10) |
| 6 | `tests/test_agent_cli_adapters.py::test_normal_mode_without_web_search_starts_the_cli_exactly_as_secure_mode_does` | 14 | 28 | antigravity windows 7, windows 7 | 2026-12-10 | 2026-12-10 | fixed in b66ffc3 (2026-12-10) |
| 7 | `tests/test_ai_mode.py::test_one_writer_and_one_reader_of_the_mode_in_the_whole_app` | 12 | 24 | windows 12 | 2026-12-10 | 2026-12-10 | fixed in 6a83da8 (2026-12-10) |
| 8 | `tests/e2e/test_map_no_overlap_e2e.py::test_a_region_lying_in_another_ones_disc_keeps_its_papers_apart_also_after_clean_up` | 10 | 20 | linux 5, windows 5 | 2026-12-06 | 2026-12-10 | fixed in 8e826ff (2026-12-10); unreliable (open, tests/UNRELIABLE.md) |
| 9 | `tests/e2e/test_ui_alignment_e2e.py::test_rows_line_up` | 9 | 18 | linux 9 | 2026-12-05 | 2026-12-10 | fixed in 3053651 (2026-12-10) |
| 10 | `tests/e2e/test_citecheck_e2e.py::test_a_wrong_page_shows_unverified_and_a_right_one_does_not` | 8 | 16 | linux 3, windows 5 | 2026-12-05 | 2026-12-07 | open |
| 11 | `tests/e2e/test_grow_e2e.py::test_lines_travel_out_and_back` | 7 | 13 | linux 7 | 2026-12-01 | 2026-12-10 | fixed in 2e23100 (2026-12-10) |
| 12 | `tests/e2e/test_stream_perf_e2e.py::test_a_long_answer_streams_without_redoing_the_whole_answer` | 6 | 12 | linux 6 | 2026-12-10 | 2026-12-10 | fixed in 0063388 (2026-12-10) |
| 13 | `tests/e2e/test_chat_feel_e2e.py::test_nothing_already_drawn_moves_while_an_answer_is_written` | 6 | 12 | linux 6 | 2026-12-10 | 2026-12-10 | fixed in c931957 (2026-12-10) |
| 14 | `tests/e2e/test_vault_export_e2e.py::test_export_with_a_passphrase_and_import_it_back` | 6 | 12 | windows 6 | 2026-12-06 | 2026-12-10 | open |
| 15 | `tests/e2e/test_project_style_e2e.py::test_the_project_style_follows_to_a_second_browser_through_the_library` | 6 | 12 | linux 5, windows 1 | 2026-12-06 | 2026-12-10 | open |
| 16 | `tests/test_pdftext.py::test_windows_job_object_ends_a_child_at_its_cpu_time_and_with_the_job` | 6 | 12 | platforms windows 2, windows 4 | 2026-12-05 | 2026-12-05 | open |
| 17 | `tests/e2e/test_shortcuts.py::test_viewer_side_panel_keys_ask_tab_focus_directions_and_writing_help` | 6 | 11 | linux 6 | 2026-11-23 | 2026-12-10 | fixed in 68814a7 (2026-12-10) |
| 18 | `tests/e2e/test_undo_e2e.py::test_a_deleted_note_comes_back_with_its_text_highlight_link_and_region` | 5 | 10 | linux 5 | 2026-12-10 | 2026-12-10 | fixed in 68814a7 (2026-12-10) |
| 19 | `tests/e2e/test_e2e.py::test_resizing_the_window_and_changing_screens_keep_the_map_whole` | 5 | 10 | linux 2, windows 3 | 2026-12-06 | 2026-12-10 | fixed in 0063388 (2026-12-10) |
| 20 | `tests/test_vault_export_crypt.py::test_encrypted_export_and_import_round_trip_through_the_api` | 5 | 10 | platforms windows 1, windows 4 | 2026-12-05 | 2026-12-09 | open |
| 21 | `tests/test_localauth.py::test_the_launcher_and_scripts_send_the_token` | 5 | 10 | linux 1, platforms windows 1, windows 3 | 2026-12-05 | 2026-12-07 | open |
| 22 | `tests/e2e/test_extension_e2e.py::test_annotate_survives_rewrites_and_handles_nesting_dark_pages_and_keys` | 4 | 8 | windows 4 | 2026-12-06 | 2026-12-10 | unreliable (fixed, tests/UNRELIABLE.md) |
| 23 | `tests/e2e/test_findbar_e2e.py::test_find_in_chat_steps_through_table_code_math_and_closes` | 4 | 8 | linux 4 | 2026-12-10 | 2026-12-10 | fixed in a23f666 (2026-12-10) |
| 24 | `tests/e2e/test_slides_present_e2e.py::test_export_menu_saves_the_deck_as_a_pdf_and_as_a_handout` | 4 | 8 | linux 4 | 2026-12-05 | 2026-12-06 | open |
| 25 | `tests/e2e/test_figure_paths_e2e.py::test_figures_still_select_copy_and_edit_under_the_mac_windows_no_select_css` | 4 | 8 | linux 2, windows 2 | 2026-12-05 | 2026-12-05 | open |
| 26 | `tests/e2e/test_chat_scope_e2e.py::test_the_paperclip_attaches_papers_as_small_chips_in_general` | 5 | 7 | linux 5 | 2026-12-02 | 2026-12-05 | open |
| 27 | `tests/e2e/test_pdf_merge_e2e.py::test_this_is_the_pdf_of` | 4 | 7 | linux 4 | 2026-12-03 | 2026-12-07 | open |
| 28 | `tests/e2e/test_viewer_keeps_server_e2e.py::test_a_viewer_keeps_the_server_after_the_window_closes_and_finds_it_again_after_a_restart` | 6 | 6 | linux 6 | 2026-12-02 | 2026-12-03 | unreliable (fixed, tests/UNRELIABLE.md) |
| 29 | `tests/test_scale.py::test_latency_at_2000_notes` | 5 | 6 | platforms mac 1, platforms ubuntu 1, platforms windows 2, windows 1 | 2026-11-11 | 2026-12-10 | unreliable (fixed, tests/UNRELIABLE.md) |
| 30 | `tests/e2e/test_slide_templates_e2e.py::test_add_a_potx_in_settings_rename_it_and_remove_it` | 5 | 6 | windows 5 | 2026-12-02 | 2026-12-09 | open |

## By file (the order of a full run, before the job's own failures are put first)

| # | file | failures | score | by platform (score) |
|---|---|---|---|---|
| 1 | `tests/e2e/test_slides_system_e2e.py` | 27 | 54 | linux 34, windows 20 |
| 2 | `tests/e2e/test_stream_perf_e2e.py` | 22 | 42 | linux 42 |
| 3 | `tests/e2e/test_slides_math_e2e.py` | 20 | 40 | linux 22, windows 18 |
| 4 | `tests/test_agent_cli_adapters.py` | 22 | 39 | linux 2, windows 37 |
| 5 | `tests/e2e/test_map_no_overlap_e2e.py` | 14 | 28 | linux 12, mac 6, windows 10 |
| 6 | `tests/e2e/test_e2e.py` | 20 | 25 | linux 14, windows 11 |
| 7 | `tests/test_ai_mode.py` | 12 | 24 | windows 24 |
| 8 | `tests/e2e/test_ui_alignment_e2e.py` | 9 | 18 | linux 18 |
| 9 | `tests/e2e/test_vault_export_e2e.py` | 8 | 16 | mac 4, windows 12 |
| 10 | `tests/e2e/test_citecheck_e2e.py` | 8 | 16 | linux 6, windows 10 |
| 11 | `tests/e2e/test_shortcuts.py` | 9 | 14 | linux 11, windows 3 |
| 12 | `tests/e2e/test_project_style_e2e.py` | 7 | 14 | linux 10, windows 4 |
| 13 | `tests/e2e/test_grow_e2e.py` | 7 | 13 | linux 13 |
| 14 | `tests/e2e/test_chat_scope_e2e.py` | 9 | 12 | linux 10, windows 2 |
| 15 | `tests/e2e/test_undo_e2e.py` | 6 | 12 | linux 12 |
| 16 | `tests/e2e/test_chat_feel_e2e.py` | 6 | 12 | linux 12 |
| 17 | `tests/test_localauth.py` | 6 | 12 | linux 2, windows 10 |
| 18 | `tests/test_pdftext.py` | 6 | 12 | windows 12 |
| 19 | `tests/e2e/test_mobile_e2e.py` | 11 | 11 | linux 9, windows 2 |
| 20 | `tests/e2e/test_slides_present_e2e.py` | 5 | 10 | linux 10 |
| 21 | `tests/e2e/test_findbar_e2e.py` | 5 | 10 | linux 10 |
| 22 | `tests/e2e/test_backup_e2e.py` | 5 | 10 | linux 10 |
| 23 | `tests/e2e/test_ocr_e2e.py` | 5 | 10 | linux 6, mac 2, windows 2 |
| 24 | `tests/e2e/test_private_notice_e2e.py` | 5 | 10 | linux 2, mac 4, windows 4 |
| 25 | `tests/test_vault_export_crypt.py` | 5 | 10 | windows 10 |
| 26 | `tests/test_scale.py` | 8 | 9 | linux 1, mac 1, windows 7 |
| 27 | `tests/e2e/test_pdf_merge_e2e.py` | 5 | 9 | linux 9 |
| 28 | `tests/test_cite.py` | 7 | 8 | linux 5, windows 3 |
| 29 | `tests/e2e/test_slide_templates_e2e.py` | 6 | 8 | linux 2, windows 6 |
| 30 | `tests/e2e/test_extension_e2e.py` | 4 | 8 | windows 8 |

## Checks of the installed-app scripts

| check | failures | where | last |
|---|---|---|---|
| windows_update.py: a release whose server doesn't start: this version is put back, and opens | 15 | windows-update windows-11-arm, plain 4, windows-update windows-latest, odd 9, windows-update windows-latest, plain 2 | 2026-12-09 |
| windows_installed.py: eight PDFs at once | 17 | windows-installed windows-11-arm, odd 5, windows-installed windows-11-arm, plain 4, windows-installed windows-latest, odd 4, windows-installed windows-latest, plain 4 | 2026-11-23 |
| windows_installed.py: opens from the Start menu, with spaces and non-code-page characters in its folders | 7 | windows-installed windows-11-arm, odd 2, windows-installed windows-11-arm, plain 2, windows-installed windows-latest, odd 2, windows-installed windows-latest, plain 1 | 2026-12-05 |
| windows_speed.py: a library of 1,500 opens | 5 | windows-update windows-11-arm, plain 1, windows-update windows-latest, odd 3, windows-update windows-latest, plain 1 | 2026-12-10 |
| windows_update.py: its window comes back by itself, where it was and as big, with the library as it was | 5 | windows-update windows-11-arm, plain 1, windows-update windows-latest, odd 3, windows-update windows-latest, plain 1 | 2026-12-10 |
| windows_update.py: opens from the Start menu after all that, with the library as it was | 5 | windows-update windows-11-arm, plain 1, windows-update windows-latest, odd 3, windows-update windows-latest, plain 1 | 2026-12-10 |
| windows_speed.py: a new library opens (first start ever, then again) | 4 | windows-update windows-latest, odd 3, windows-update windows-latest, plain 1 | 2026-12-10 |
| windows_speed.py: the everyday things are quick with 1,500 | 4 | windows-update windows-latest, odd 3, windows-update windows-latest, plain 1 | 2026-12-10 |
| windows_speed.py: the map moves smoothly, in Edge | 4 | windows-update windows-latest, odd 3, windows-update windows-latest, plain 1 | 2026-12-10 |
| windows_update.py: a leftover marker from an older version's dead update: opens at once | 4 | windows-update windows-11-arm, plain 2, windows-update windows-latest, odd 2 | 2026-12-10 |
| windows_update.py: a release that can't be installed here: refused with a reason, and nothing was stopped | 3 | windows-update windows-11-arm, plain 1, windows-update windows-latest, odd 1, windows-update windows-latest, plain 1 | 2026-12-05 |
| windows_update.py: opens while a newer release is out | 3 | windows-update windows-11-arm, plain 1, windows-update windows-latest, odd 1, windows-update windows-latest, plain 1 | 2026-12-05 |
| windows_speed.py: left alone it uses next to nothing | 4 | windows-update windows-11-arm, plain 3, windows-update windows-latest, plain 1 | 2026-11-23 |
| windows_installed.py: its own window is there, and greets you | 3 | windows-installed windows-11-arm, plain 2, windows-installed windows-latest, plain 1 | 2026-12-10 |
| windows_update.py: an update killed before it got anywhere (switched off, antivirus): opens at once, on this version | 2 | windows-update windows-latest, odd 2 | 2026-12-10 |

## Steps that failed (a job also fails outside its tests)

| job | step | failures | last |
|---|---|---|---|
| linux | Run tests (API, offline, scripts, export, end-to-end browser) | 125 | 2026-12-10 |
| windows | Run tests (API, offline, scripts, export, end-to-end browser, extension) | 81 | 2026-12-10 |
| platforms windows | Run tests (everything except the browser tests) | 18 | 2026-12-10 |
| windows-update windows-latest, odd | Updating | 10 | 2026-12-10 |
| antigravity windows | The adapter's tests with the real program | 8 | 2026-12-10 |
| windows | Run tests (API, offline, scripts, export, end-to-end browser, extension) (cut off or cancelled) | 7 | 2026-12-06 |
| windows-installed windows-11-arm, plain | Drive the installed app | 8 | 2026-12-10 |
| windows-installed windows-11-arm, odd | Drive the installed app | 8 | 2026-12-05 |
| windows-update windows-11-arm, plain | Updating | 6 | 2026-12-06 |
| windows-installed windows-latest, odd | Drive the installed app | 6 | 2026-12-05 |
| impact-map | Rebuild the test map (cut off or cancelled) | 4 | 2026-12-10 |
| platforms mac | Run tests (everything except the browser tests) (cut off or cancelled) | 4 | 2026-12-10 |
| linux | Run tests (API, offline, scripts, export, end-to-end browser) (cut off or cancelled) | 4 | 2026-12-09 |
| platforms mac | Run tests (everything except the browser tests) | 6 | 2026-12-10 |
| windows-installed windows-latest, plain | Drive the installed app | 5 | 2026-12-05 |
