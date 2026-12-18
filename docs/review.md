# Independent review

Two AI models worked on this project. Claude Opus 5.5 wrote most of it. GPT Astra 6.2 wrote the part that reads and
rebuilds software environments, then reviewed the rest, twice, and was told to break it. No person has reviewed the
code yet.

The first review found 34 defects. The second checked those repairs, called 19 of them incomplete, and found 30 more.
Each review had three that were critical. The fixes to the second have been tested, but not reviewed a third time.

## First review

Where the second review found a repair incomplete, the test named here guards the part that was repaired first, and the
rest is in the second table.

| | Found | Now | Guarded by |
| --- | --- | --- | --- |
| 1 | **Critical.** Cleaning up after a move could delete the last good copy | The old copy is kept, and used, until the file is whole without it | `test_a_copy_left_behind_by_a_move_can_still_save_the_file` |
| 2 | **Critical.** An accepted upload or withdrawal could be missing after recovery | The answer waits for manifest and ledger entry to reach enough nodes, and says if they did not | `test_a_receipt_means_the_nodes_already_have_the_record` |
| 3 | **Critical.** The capsule checker accepted files that had no proof | The vault signs the list of contents. Anything missing, extra or unproved fails | `test_the_capsule_verifier_notices_every_kind_of_tampering` |
| 4 | Two processes could run one node and sign different histories | A lock on the node's folder | `test_two_processes_cannot_run_one_node` |
| 5 | A node that lost its checkpoint forgot what it had signed | It counts as damaged and signs nothing until it has relearned that history | `test_losing_the_checkpoint_does_not_make_a_witness_forget` |
| 6 | An old valid signature could cover for a new invalid one | Each signature is checked alone against the key recorded for that node | `test_a_bad_signature_is_not_covered_for_by_an_older_good_one` |
| 7 | The ledger check believed the catalogue it was checking | It asks the nodes | `test_the_ledger_check_asks_the_nodes_and_not_the_catalogue` |
| 8 | A damaged witness with a long history could never catch up | It relearns in batches | `test_a_long_history_reaches_a_witness_that_lost_its_copy` |
| 9 | One hostile node could block a recovery | Only histories signed by the vault are considered | `test_one_lying_node_cannot_stop_or_win_a_recovery` |
| 10 | Recovery missed files in unexpected places and could reuse a version number | Nodes are searched by digest. A missing version keeps its number and returns later | `test_a_version_missing_from_a_recovery_keeps_its_number_and_returns_later` |
| 11 | Recovery forgot deletions still owed to absent nodes | Withdrawals are replayed from the ledger | `test_a_withdrawal_survives_losing_the_catalogue_and_is_still_carried_out` |
| 12 | A failed recovery could not be repeated | One transaction: all or nothing | `test_a_failed_recovery_leaves_nothing_behind` |
| 13 | A crash during a move left a copy nobody knew of | Withdrawal asks every node, not only those on record | `test_withdrawing_reaches_copies_the_catalogue_does_not_know_about` |
| 14 | Two threads could work the deletion queue and lose an item | One at a time | `test_deletions_are_carried_out_one_queue_at_a_time` |
| 15 | A node could report a deletion that a crash had interrupted | Repeating it finishes the job, quarantine included | `test_deleting_again_finishes_what_a_crash_interrupted` |
| 16 | Two vaults could share one PostgreSQL database | An advisory lock, taken again after a dropped connection | `test_a_dropped_database_connection_does_not_let_a_second_vault_in` |
| 17 | A damaged catalogue could make a download serve another file | The bytes are checked against the version's own digest | `test_a_catalogue_that_points_at_the_wrong_content_is_caught` |
| 18 | Software whose digest the operator trusts runs as the vault's account | **Kept on purpose.** Off by default, and [documented](threat-model.md#running-archived-software) | |
| 19 | SQLite's `INSERT OR REPLACE` slipped past the append-only triggers | A third trigger | `test_replacing_a_ledger_row_is_refused_by_the_database` |
| 20 | One node sending nonsense stopped maintenance for all | Answers are validated and their size is limited | `test_a_node_that_talks_nonsense_does_not_stop_the_others` |
| 21 | Damaged manifests were never repaired | They are re-read and replaced | `test_a_damaged_manifest_is_noticed_and_replaced` |
| 22 | A slow check could undo the record of a newer upload | A copy's generation rises with every write | `test_a_slow_check_cannot_condemn_what_an_upload_replaced` |
| 23 | `check` succeeded while every copy was offline | Unreadable files are counted, whatever the reason | `test_an_outage_of_everything_counts_as_unreadable` |
| 24 | Sharing one asset showed links to others and who else could read it | Both are hidden from readers. Links remain in the downloaded manifest | `test_sharing_one_asset_reveals_nothing_about_others` |
| 25 | Check times showed that someone already had the same file | Nothing from before your own upload is shown | `test_a_second_owner_cannot_tell_that_the_file_was_here_before` |
| 26 | Notes outlived a withdrawal, and a running rebuild went on | Notes go too, and the rebuild is stopped | `test_withdrawing_stops_the_program_that_is_running` |
| 27 | A key replaced at the wrong moment still opened a session | Checked and opened in one transaction | `test_a_key_replaced_during_sign_in_opens_nothing` |
| 28 | Live updates went on after access ended, and piled up for slow browsers | The session is checked again each time, and waiting updates are merged | `test_the_live_stream_ends_with_the_right_to_listen` |
| 29 | A drill could write free text into the permanent ledger | Only resolved IDs are recorded | `test_a_drill_cannot_put_free_text_in_the_permanent_record` |
| 30 | Output that PostgreSQL cannot store left a rebuild "running" for ever | Such characters are shown as replacements. The digest is of the original | `test_output_no_database_would_take_is_still_recorded` |
| 31 | An asset with over a thousand versions could not be withdrawn | Locks are taken in a loop, and deletions run in parallel | `test_a_very_long_version_history_can_still_be_withdrawn` |
| 32 | On Windows a crafted address could make the vault look up network paths | Judged as text before the disk is touched | `test_the_console_never_looks_outside_its_folder` |
| 33 | Half a line left by a crash spoiled the next ledger entry | Cut off at the last complete line | `test_half_a_line_left_by_a_crash_does_not_spoil_the_next_entry` |
| 34 | A test did not check what its name said | It does now | `test_nothing_more_is_read_once_an_upload_is_too_large` |

The reviewer also advised cutting erasure coding, capsules and checking in the browser, as risk without benefit. They
stayed, because they are what the measurements and the claims about outliving the software rest on.

## Second review

| | Found | Now | Guarded by |
| --- | --- | --- | --- |
| 1 | **Critical.** Recovery could delete the last bytes of a file whose manifest was briefly out of reach | Nothing that an unrecovered version needs is deleted | `test_a_recovery_deletes_nothing_that_a_version_it_has_not_found_yet_needs` |
| 2 | **Critical.** A withdrawal made while a recovery was still running could be undone | The ledger is read again in the same transaction. Withdrawals win | `test_what_is_withdrawn_during_a_recovery_stays_withdrawn` |
| 3 | **Critical.** After nodes were exchanged, recovery could miss an acknowledged withdrawal | The ledger records who the witnesses are. Recovery needs enough of those too | `test_recovery_asks_the_nodes_that_were_witnesses_not_only_those_it_is_given` |
| 4 | A vault that lost its claim on PostgreSQL could go on writing for a moment | Every write checks the claim, and a new owner waits for writes in progress | `test_a_new_owner_waits_for_what_the_old_one_is_still_writing` |
| 5 | A delayed deletion could remove a file stored after it | A node handles requests for a file in the order they arrived | `test_a_request_that_waited_cannot_undo_a_later_one` |
| 6 | Coded pieces could be forgotten on a node that never had the manifest | The ledger lists the pieces | `test_pieces_are_deleted_even_if_no_manifest_is_left_to_name_them` |
| 7 | A faulty node could vouch for itself and have the last good copy deleted | The vault fetches and hashes what remains before it deletes | `test_a_node_cannot_have_the_last_good_copy_deleted_by_claiming_to_have_one` |
| 8 | After recovering a long ledger, healthy nodes never signed again | A node says how far it has come | `test_a_recovered_vault_with_a_long_history_gets_signatures_again` |
| 9 | The browser let the vault choose how many witnesses it needed, and which | Most of the advertised nodes and most of those known before must sign. Each key counts once | `trust.test.ts` |
| 10 | An entry could be proved under a history the page had rejected | Proofs lead to the state the page has judged, and to no other | `ledger.spec.ts` |
| 11 | The text beside a proof did not come from the bytes that were proved | It does now. Only people's names come from the catalogue | |
| 12 | `afterlife rebuild` ran a capsule's program before checking the capsule | Checked first. `--vault-key` names the key to expect | `test_a_project_is_rebuilt_from_a_capsule` |
| 13 | With 16 nodes or more, two tasks could wait for each other for ever | The pool grows with the number of nodes | `test_one_task_per_node_never_takes_every_worker` |
| 14 | In Docker, a node that was taken over could reach the others | Each has a network of its own, shared only with the vault | `smoke.py` |
| 15 | A manifest given to a reader names linked assets | **Accepted.** It is signed whole, and [documented](threat-model.md#what-other-users-can-see-by-design) | |
| 16 | *Verify* and *repair* could report on another file if the catalogue was damaged | Refused | `test_checking_a_version_never_reports_on_other_content` |
| 17 | During an outage, where a file was placed showed that it was already here | It is placed like a new one | `test_a_file_that_is_already_here_is_placed_like_a_new_one` |
| 18 | The console said more than was known about deletions and signatures | Reworded | |
| 19 | The console could announce a repair after a mere timeout | Only for copies that were damaged or missing | |
| 20 | A capsule made after nodes were retired failed its own check | It names the current witnesses | `test_a_capsule_made_after_nodes_were_retired_still_checks_out` |
| 21 | The capsule checker accepted an empty list of tag files | Both lists must be complete | `test_the_capsule_verifier_notices_every_kind_of_tampering` |
| 22 | The browser accepted malformed signatures and proofs | Every field has one valid form | `proof.test.ts` |
| 23 | A rebuild whose result could not be saved stayed "running" | Closed before the next one starts | `test_a_result_that_could_not_be_saved_does_not_block_the_next_attempt` |
| 24 | A container went on running after the vault had died | It is named after its job, and removed at the next start | `test_a_restart_keeps_the_queue_but_never_repeats_what_was_running` |
| 25 | Docker installed the project's own list and not the one that was checked | It installs the checked list | `test_docker_contract` |
| 26 | Line endings were changed before the output was hashed | Not in containers. Only for Python run directly on Windows | `test_docker_contract` |
| 27 | One broken node kept the whole Docker setup from starting | The vault starts without it | `smoke.py` |
| 28 | Two runs of the container test could delete each other's data | Each run has a name of its own | |
| 29 | A tab went on under the old name after someone else had signed in | It notices, and starts afresh | `people.spec.ts` |
| 30 | Recovery could succeed and not show the new access key | The key is always shown | `test_an_owner_gets_their_key_even_if_the_first_check_fails` |

## Known and accepted

- If a vault dies while it is moving a copy, the node may keep a copy that the catalogue does not list. It stays
  until the file is withdrawn, which asks every node.
- A node that was itself restored from an old backup can hide a withdrawal from a recovery, if it is the only one of
  the needed nodes that saw it.
- While a recovery is missing a version, deletions that might affect it wait. They wait for ever if it never returns.
