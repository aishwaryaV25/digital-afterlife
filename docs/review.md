# Independent review

Two AI models worked on this project. Claude Opus, first 5.5 and then 5.6, wrote most of it. GPT Astra 6.2 wrote the part
that reads and rebuilds software environments, then reviewed the rest, eight times, and was told to break it. No person has
reviewed the code yet.

The first review found 34 defects. The second checked those repairs, called 19 of them incomplete, and found 30 more.
Each of the two had three that were critical. The third looked only at what was added since: recovery kits, the new
parts of the console, monitoring, and the setups for HTTPS, Kubernetes and releases. It found 31. The fourth checked
those repairs, called 17 of them incomplete, and found 21 more, among them three that were critical. A last look at only
those fixes led to the six at the end of the fourth table. The fifth looked at the public website and found ten. Neither
those six nor the repairs after the fifth have been reviewed again, only tested.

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

## Third review

| | Found | Now | Guarded by |
| --- | --- | --- | --- |
| 1 | Replacing the recovery key could leave nobody with a working one, if the answer got lost | The old one works until somebody confirms having the new one | `test_the_old_key_works_until_someone_has_the_new_one` |
| 2 | A right that was taken away could come back with a recovery | The nodes have the entry before the answer is sent, or the answer says so | `test_taking_something_away_is_on_record_at_once` |
| 3 | A replaced recovery key could come into use again after a recovery | It is recognised, and the vault asks for a new one | `test_a_replaced_key_does_not_come_back_into_use` |
| 4 | Recovery accepted a history that the kit proved was too short | The kit says how long it was, and it must match | `test_a_history_older_than_the_kit_is_not_believed` |
| 5 | An old kit could undo a deliberate new beginning | The ledger says that there was one | `test_an_old_kit_does_not_undo_a_new_beginning` |
| 6 | A recovery that was refused had already changed files | Everything is checked first | `test_a_recovery_that_is_refused_changes_nothing` |
| 7 | With very many people, the vault could rely on a kit that recovery would refuse to read | Both have the same limit, and it is checked before anything else | `test_a_kit_that_a_recovery_would_refuse_is_never_relied_on` |
| 8 | A node's word was enough to delete older kits | Kits are read back first, and nodes under suspicion do not count | `test_a_node_that_only_says_it_has_the_kit_does_not_count`, `test_old_kits_are_not_deleted_before_the_new_one_is_safe` |
| 9 | Files that one person was uploading could end up with the next to sign in | Uploads belong to a person, in the console and in the vault | `console.spec.ts`, `test_an_upload_is_only_taken_from_the_person_who_began_it` |
| 10 | The images that were published were not the ones that had been searched for holes | Both kinds are built once, searched, and only then named | |
| 11 | Made-up HTTP methods could fill the vault's memory | They are counted as one | `test_made_up_methods_do_not_fill_the_memory` |
| 12 | A second recovery that was interrupted could not be repeated | One transaction | `test_an_interrupted_recovery_can_be_run_again` |
| 13 | Files found after a recovery could stay with the wrong person | They go to their owners in the same step | `test_files_found_later_go_to_their_owners_too` |
| 14 | Recovery could report a working admin where there was none | People without a key are marked, and not counted | `test_an_admin_without_a_working_key_is_not_counted_on` |
| 15 | The recovery key showed on the screen while typing, and the console kept it after closing | Hidden, and forgotten | |
| 16 | One slow node held up the search for kits | All are asked at once, for a limited time | `test_one_slow_node_does_not_hold_up_the_others` |
| 17 | Closing the vault could pull the ground from under a kit on its way | It waits | `test_closing_the_vault_waits_for_the_kits` |
| 18 | Versions that a recovery had not found were mentioned nowhere | On the pages *Vault* and *What if*, on the dashboard, and in an alert | `test_versions_that_a_recovery_did_not_find_are_not_passed_over`, `alerts.test.yaml` |
| 19 | Crashes in the vault were not counted as errors | They are | `test_a_crash_counts_as_an_error` |
| 20 | A new kit inherited the good name of the one before | Each is confirmed for itself | `test_what_is_known_of_one_kit_is_not_said_of_the_next` |
| 21 | With two vaults in a cluster, nobody heard when one disappeared | Each has its own name in the alerts | `releases.test.yaml` |
| 22 | With Argo CD the metrics token changed at every rendering | It can come from a Secret of your own | `smoke_cluster.py` |
| 23 | A quotation mark in a node's secret kept the vault in Kubernetes from starting | Secrets no longer pass through JSON | `test_a_secret_can_come_from_its_own_variable` |
| 24 | Two releases could claim the same disks | Their names cannot meet any more | |
| 25 | *Already here* could be said of a file that was not | Found by fingerprint, not by words | `test_only_the_same_content_is_found_by_its_fingerprint` |
| 26 | An upload sent again after a broken connection could be stored twice | The same attempt gets the same answer | `test_an_upload_sent_twice_arrives_once` |
| 27 | The map counted pieces on nodes that had been removed | Not any more | `test_a_node_that_was_removed_has_nothing_to_offer` |
| 28 | With an unusual port, plain HTTP led nowhere | The port is in the address | `smoke.py` |
| 29 | The cluster test would not have noticed open nodes or a wrong certificate | It tries both, with a pod that may reach everything and a certificate of its own | `smoke_cluster.py` |
| 30 | A PDF page that failed left the one before under its number | It is cleared, and the failure shown | `console.spec.ts` |
| 31 | The demo wrote its recovery key where others on the computer could read it | Readable only by its owner | |

## Fourth review

Most of these were the rest of something in the third table, or came from two changes that met: recovery kits on one
side, and a new way of reserving and deleting files on the other.

| | Found | Now | Guarded by |
| --- | --- | --- | --- |
| 1 | **Critical.** On PostgreSQL, an upload at the wrong moment could hide that a version was missing, and let its last pieces be deleted | Counted in one statement, so nothing can come between | `test_what_is_missing_is_counted_in_one_statement` |
| 2 | **Critical.** If two people replaced the recovery key at once, the console could confirm a key that nobody had | The answer names the key it carries. Later, only typing the key confirms it | `test_a_new_key_comes_with_its_own_name`, `console.spec.ts` |
| 3 | **Critical.** A new vault on the nodes of a lost one deleted the lost one's recovery kits | It deletes them only where its own history is vouched for, and `init` refuses such nodes | `test_the_kits_of_another_vault_are_left_alone`, `test_a_new_vault_does_not_begin_on_the_nodes_of_a_lost_one` |
| 4 | *Enough nodes* could count nodes that had the kit but not the history that goes with it | Both are needed | `test_a_kit_without_its_history_is_not_relied_on` |
| 5 | A crash while a key was being confirmed could leave the old one in use | Finished at the next start. Old kits stay until the nodes know of the new key | `test_a_crash_while_confirming_loses_nothing`, `test_a_confirmation_is_on_the_nodes_before_the_old_kits_go` |
| 6 | A script that replaced the key counted as someone who had it | The new key waits for `--confirm` | `test_a_recovery_key_counts_once_it_was_typed` |
| 7 | A key that was replaced before anyone had it could come into use through a recovery | Only the last confirmed key and the newest one count | `test_a_key_that_was_superseded_before_anyone_had_it_does_not_count` |
| 8 | A slow node could cost someone their new access key, because the answer waited for it | It waits ten seconds at most, then says that the change is not on record yet | `test_a_slow_node_does_not_cost_anyone_their_new_key` |
| 9 | An interrupted recovery could keep the stand-in admin's key to itself | It is printed as soon as it is valid | `test_whoever_recovers_gets_the_key_before_anything_else_can_go_wrong` |
| 10 | After one failed attempt, missing versions were not looked for again | Tried again with every round | `test_bringing_back_what_is_missing_is_tried_again` |
| 11 | Withdrawing a file left the bytes of its missing versions on the nodes | They go as soon as they are found | `test_withdrawing_reaches_versions_that_are_still_missing` |
| 12 | With the newest version missing, an upload was compared with the wrong one | Compared with the history | `test_what_is_identical_is_judged_by_the_history` |
| 13 | The map said that every file survives while versions were missing | It says what is missing first | |
| 14 | Looking for a file that is already here could answer for the next person to sign in | The question says who is asking | `test_an_upload_is_only_taken_from_the_person_who_began_it` |
| 15 | Opening many large kits at once could fill the memory | Only the newest of each node is kept | |
| 16 | The vault could wait an hour before closing | It notices at once | `test_closing_is_noticed_at_any_moment` |
| 17 | A vault and a node of another release could still get the same name, and so the same disk | Nodes have `--` in their names, and releases never do | `ci.yml` |
| 18 | **Critical.** A kit that was damaged on the vault's disk was handed out again, and intact ones were deleted for it | Its name says what it should look like. A damaged one is made anew | `test_a_damaged_kit_is_not_handed_out_again` |
| 19 | The console confirmed a key before it had opened a kit with it, and told people to throw the old one away too early | It opens the kit first, and says whether enough nodes have it | `console.spec.ts` |
| 20 | A kit could reach nodes that did not have its history, and stand in the way of an older one that worked | It goes only where its history is | `test_a_kit_without_its_history_is_not_relied_on` |
| 21 | A node that no longer took part in the history kept the kits of a replaced key | They are deleted there too | `test_a_node_that_fell_out_still_loses_the_kits_of_an_old_key` |
| 22 | If another disk answered under a node's name, what was known of the first one was believed of it | Each node says who it is before it is given or told anything | `test_whoever_answers_under_a_name_has_to_be_the_same_node` |
| 23 | A damaged `recovery.json` kept the vault from starting | It starts, and asks for a new recovery key | `test_a_damaged_recovery_file_does_not_stop_the_vault` |

Four more were accepted, and are listed below. That everyone sees how many versions are missing is in the
[threat model](threat-model.md). Kits of an earlier format, which recovery no longer reads, never left this project.

## Fifth review

| | Found | Now | Guarded by |
| --- | --- | --- | --- |
| 1 | Two requests with the same name looked alike, so an admin could let in the wrong person | Each has a code that the visitor can tell the admin | `test_two_visitors_with_the_same_name_can_be_told_apart` |
| 2 | Coming back from a public page after signing out elsewhere showed the file names for a moment | The vault asks who is there before it shows anything | `site.spec.ts` |
| 3 | Two accounts could have names that look identical, so a file could be shared with the wrong one | Both spellings of an accented letter count as one | `test_a_name_that_only_looks_like_another_is_taken` |
| 4 | What a visitor wrote was deleted after 14 days only if somebody else asked after that | The monitor deletes it | `test_what_a_visitor_wrote_goes_after_a_while_even_if_nobody_else_asks` |
| 5 | In the demonstration, everyone who opens it can read the requests of real visitors | The form says so | |
| 6 | Readers could see when somebody asked for an account | Only admins are told | `test_only_admins_hear_that_someone_asked` |
| 7 | A key approved while it was being tried was called unknown | It opens the vault | `test_a_key_approved_while_it_is_tried_is_not_called_unknown` |
| 8 | Three browser tests looked for a button under its old name | Corrected | |
| 9 | Someone approved just before the vault is lost is missing afterwards | **Accepted**, as for anyone added by hand, and [documented](operations.md#if-the-vault-is-lost) | |
| 10 | After asking for an account, signing in leads to the first page, not to the link that the visitor had opened | **Accepted** | |

## Sixth review

Of the two newest parts, [passing files on](architecture.md#files-can-be-passed-on) and
[locking files with cards](architecture.md#a-file-can-be-locked-with-cards), before they were released.

| | Found | Now | Guarded by |
| --- | --- | --- | --- |
| 1 | The page said that nobody gets anything while the owner signs in, but a gift for a date opens on that date | That is what a date is for. The page says so | |
| 2 | A vault whose clock is days behind could take the last confirmation and set an end that had already passed | The time is counted from one shared mark, see 2 below | `test_a_vault_whose_clock_is_behind_does_not_shorten_the_wait` |
| 3 | A stop of up to an hour, or being suspended between two rounds, used up waiting time | Any gap of more than ten minutes is added to the wait, and all of the time in which someone could not sign in | `test_a_pause_counts_for_ten_minutes_at_most`, `test_being_locked_out_between_two_rounds_does_not_count_either` |
| 4 | **Critical.** Choosing one file on its own page could end up as a gift of everything, if the owner has more than 100 files | The file is looked up by itself. If it cannot be passed on, the page says so | |
| 5 | A forgotten window could change the plan of whoever signed in since | Every change names the person it is meant for | `test_a_forgotten_window_cannot_undo_a_newer_plan_or_touch_that_of_someone_else` |
| 6 | A forgotten window could bring back an heir who had been removed | Every change names the version of the plan that it replaces | `test_a_plan_that_changed_since_it_was_read_is_not_replaced` |
| 7 | A stolen access key can change a plan, or speak for someone who is trusted | **Accepted.** The key is the person, here as everywhere. [The threat model](threat-model.md#what-it-does-not-protect-against) says so | |
| 8 | After a recovery, a file could be given a second time although its owner had taken it back | Every file that is given goes on record, and is given once | `test_what_was_taken_back_does_not_return_with_a_recovery` |
| 9 | A file that was missing during the handover, and came back later, counted as given | The next round gives it | `test_a_file_that_returns_after_the_handover_is_still_passed_on` |
| 10 | **Critical.** Cancelling the print dialog, or choosing another file, could lose the only cards | The page asks until the person says that they have the file and the cards | [`pass-on.spec.ts`](../web/e2e/pass-on.spec.ts) |
| 11 | A second locked file with the same name and size showed what was in the first one | Each file starts locked | `pass-on.spec.ts` |
| 12 | What an owner took back while a large gift was under way was given again a moment later | The gift remembers how far it got | `test_what_was_taken_back_between_two_parts_stays_so` |
| 13 | *I am still here* said that nobody gets anything, even if it came too late | It says what has been passed on | `test_who_comes_back_halfway_or_too_late_is_told_so` |
| 14 | One unreadable plan in the history would have stopped a whole recovery | It is left out, with a warning | `test_a_plan_that_cannot_be_read_does_not_stop_a_recovery` |
| 15 | A damaged file was blamed on the cards | The message names both possibilities | `pass-on.spec.ts` |

While these were corrected, two more came up. Moving from one locked file to another in the archive could show the
content of the first, and pressing *Play* could stop the page when the first picture carried a time from before the click.

The same reviewer then checked these repairs. It called ten of the fifteen incomplete, and found twelve defects in all:

| | Found | Now | Guarded by |
| --- | --- | --- | --- |
| 1 | If looking up the chosen file failed, the form still began with a gift of everything | There is no form until the file is known, or left out on purpose | `pass-on.spec.ts` |
| 2 | Vaults that took turns, or restarted often, never let any time pass, and before the first round a wrong clock could still shorten the wait | Each plan says up to when its time was counted, and vaults that share a catalogue go by the clock of the database. A pause counts for ten minutes at most | `test_time_passes_as_usual_when_vaults_take_turns`, `test_a_pause_counts_for_ten_minutes_at_most` |
| 3 | Being suspended twice between two rounds was counted twice, or not at all | Time is counted at the moment when someone can no longer sign in, and when they can again | `test_being_locked_out_twice_counts_once_each_time` |
| 4 | A window with an old plan could be told the number of a newer one, and bring back an heir who had been removed | Saving answers with the number of what was saved. An open form keeps what was entered, says that the plan has changed, and cannot save | `pass-on.spec.ts` |
| 5 | A recovery could give away a file that was added after the handover, if clocks differed | The order in the ledger decides, not the time | `test_what_was_taken_back_does_not_return_with_a_recovery` |
| 6 | Two gifts that meant the same file for the same person undid each other's taking back | On the day someone is gone, each person gets each file once | `test_what_was_left_twice_is_given_once` |
| 7 | Saving a plan while a recovery still missed a file dropped the gift of that file. A gift of a deleted file was reported as passed on | Such gifts stay in the plan, and the page says how many there are. It also says if there was nothing to pass on | `test_saving_while_a_file_is_missing_does_not_drop_its_gift`, `test_a_plan_can_come_true_with_nothing_left_to_give` |
| 8 | A plan that names someone twice stopped the recovery of everything | It is left out. So is any other plan that the database refuses | `test_a_plan_that_cannot_be_read_does_not_stop_a_recovery`, `test_not_even_a_plan_that_the_database_refuses_stops_a_recovery` |
| 9 | A second file that took long to read could push away the cards of the first | Only what was begun last counts | `pass-on.spec.ts` |
| 10 | A catalogue made by an earlier build of these features is not upgraded | **No change.** There was no release with them | |
| 11 | Any file that came back made every completed plan go through all files again | Only the plan of its owner does, with an index for it | |
| 12 | An admin's open page did not show whom the alert is about, and the alert counted suspended people | Both follow the same rule, and the page keeps up | `test_a_wait_that_an_admin_should_know_of_is_counted` |

A third look, at these twelve only, called eight of them incomplete:

| | Found | Now | Guarded by |
| --- | --- | --- | --- |
| 1 | **Critical.** A damaged plan in the history, with a date but no file, would have given away every file on that date | It is left out | `test_a_plan_that_cannot_be_read_does_not_stop_a_recovery` |
| 2 | Someone who took back that the owner is gone, while the owner was suspended, and then said it again, found the old wait still running | The wait ends with its reason, also while the owner is suspended | `test_taking_it_back_ends_the_wait_even_while_the_owner_is_suspended` |
| 3 | A gift for a date and one of everything, due at the same moment, could undo that a file was taken back | The one with the date comes first, and the other sees that | `test_a_gift_for_a_date_that_is_due_at_the_same_time_is_the_same_promise` |
| 4 | When a clock was set back by some minutes and forward again, those minutes counted twice | Nothing counts until it is as late as it was | `test_minutes_do_not_count_twice_when_a_clock_is_corrected` |
| 5 | *Remove the plan*, asked about one plan, removed the newer one from another window | The question is about the plan that was there when it was asked | `pass-on.spec.ts` |
| 6 | A file that came back while its owner was changing the plan lost its gift when they saved | A window that has not seen the gift cannot save | `test_saving_while_a_file_is_missing_does_not_drop_its_gift` |
| 7 | A file that came back while everything was being passed on could be skipped | That gift begins again, and leaves out what it had given | `test_a_file_that_returns_behind_the_others_is_not_missed` |
| 8 | When one admin suspended somebody, another one's open page did not show it | Every open page hears of it | `test_open_pages_hear_that_someone_was_suspended` |

A fourth look, at these eight, found nothing critical, but five cases that are rare:

| | Found | Now | Guarded by |
| --- | --- | --- | --- |
| 1 | Someone who had said by mistake that the owner is gone could not take it back while the owner was suspended, because the button was missing | It is there as long as there is something to take back | `test_taking_it_back_ends_the_wait_even_while_the_owner_is_suspended` |
| 2 | An owner who came back while everything was being passed on was not told that some files had been, if another file had just come back | The plan remembers it by itself | `test_a_file_that_returns_behind_the_others_is_not_missed` |
| 3 | Two recoveries in a row could give two different plans the same number | The number includes the recovery | `test_saving_while_a_file_is_missing_does_not_drop_its_gift` |
| 4 | Minutes could still count twice if someone got a new key while the clock was being corrected | The same rule applies there | `test_minutes_do_not_count_twice_when_a_clock_is_corrected` |
| 5 | A corrected clock could make a wait that was nearly over begin anew | Once an owner was silent for long enough, only the owner can end the wait | `test_a_clock_that_is_corrected_does_not_begin_a_wait_anew` |

These five have been tested, but not reviewed again. For the last thirteen, except the dialog and the open pages, the repair
was taken out again to see that its test fails without it.

## Seventh review

This one looked only at the page that opens [a locked file](architecture.md#a-file-can-be-locked-with-cards) without the
website. It found ten defects, some of them in older code that the page now uses.

| | Found | Now | Guarded by |
| --- | --- | --- | --- |
| 1 | A browser that is too old said that the cards were wrong | The page first opens a tiny locked file of its own. If it cannot, it says so, and what else to do | `open.spec.ts`, `seal.test.ts` |
| 2 | A file with a name such as `notes.constructor` was opened, and then the page broke before it could be saved | Kinds of files are looked up in a list that has nothing else in it | `open.spec.ts` |
| 3 | The advice was to save the page from the website, and some browsers change a page when they save it | There is a link that saves the file as it is | `open.spec.ts` |
| 4 | The cards send people to an address that may belong to somebody else in thirty years | They name the saved page first, and warn about the address. The [threat model](threat-model.md) says so too | |
| 5 | A small change to the page could have removed its content policy without anyone noticing | The build stops unless everything finds its place | `open.spec.ts` |
| 6 | It promised to work in any browser, on any computer | It promises less, and asks the owner to try it once | |
| 7 | The cards named `age --decrypt` without saying for which file | They have the whole command | `open.spec.ts` |
| 8 | If the page was missing, the vault sent the console under its name | It says that there is no such page | `test_the_console_is_served_without_hiding_the_api_or_the_disk` |
| 9 | The test was content with a part of the text | It compares every byte | `open.spec.ts` |
| 10 | The tests on GitHub use only one browser | **No change yet.** A script opened it once in Firefox and in Chrome, but it was never tried in Safari | |

A second look, at these repairs only, found three more:

| | Found | Now | Guarded by |
| --- | --- | --- | --- |
| 1 | If the page's own try never ended, it showed neither the form nor the advice | After five seconds the advice comes | `open.spec.ts` |
| 2 | The command on the cards did something else if the name had a `$` in it, and could write over a newer version of the file | It is the same for every file, and works in an empty folder | `open.spec.ts` |
| 3 | An address that ended in `.HTML` still gave the console | It does not matter how it is written | `test_the_console_is_served_without_hiding_the_api_or_the_disk` |

It also noted that no test covers a try that succeeds after more than five seconds, or the checks inside the build. That is
still so.

## Eighth review

A model at Groq replaced the one on the operator's own computer. This one looked through that change and found eight
defects:

| | Found | Repair | Test |
| --- | --- | --- | --- |
| 1 | An error in one setting showed the others, and so the key for Groq or a node's secret | The message names the setting and shows no values | `test_an_error_in_the_settings_does_not_show_the_secrets` |
| 2 | A page that could not learn about Groq showed no notice, and its questions were sent all the same | The page tells the server that it showed the notice. Without that nothing is sent | `test_nothing_is_sent_for_someone_who_was_not_told` |
| 3 | The notice did not mention the date, or that whole names are sent if two people share a first name | It says "today's date" and "names" | |
| 4 | A shorter pause that Groq asked for ended a longer one | The longer one counts | `test_a_shorter_rest_does_not_end_a_longer_one` |
| 5 | After Groq had refused the key, every further question was still sent | Groq is left alone for an hour | `test_a_refused_key_is_not_tried_with_every_question` |
| 6 | An empty answer counted as a search for everything, and half a character in one made the server fail | Both count as no answer, and the rules step in | `test_the_rules_step_in_when_the_model_is_of_no_use` |
| 7 | One person could use up the questions that everyone shares | 20 a day for each person | `test_one_person_cannot_use_up_what_everyone_shares` |
| 8 | An answer that arrives in many slow pieces can take longer than the time limit | **No change.** The limit is for each piece, and Groq sends such a short answer in one | |

## Known and accepted

- If a vault dies while it is moving a copy, the node may keep a copy that the catalogue does not list. It stays
  until the file is withdrawn, which asks every node.
- A node that was itself restored from an old backup can hide a withdrawal from a recovery, if it is the only one of
  the needed nodes that saw it.
- A node can keep a recovery kit that it was told to delete. The vault cannot know.
- If the database is lost, so is the list of pieces that uploads left behind when they broke off. Those pieces stay on
  the nodes and take up space.
- If the old vault still runs during a recovery, or something it told a node to delete is still on its way, the new one
  can lose a copy that it had just found. [Switch the old one off first](operations.md#if-the-vault-is-lost).
- A recovery checks that a manifest is the one in the ledger, but not that the two say the same about the file. The vault
  writes both in one step, so they could only differ through a mistake of its own.
- After a restart, the vault no longer recognises an upload that is sent a second time with the same attempt number. The
  console looks for the content first, so this concerns other programs.
- While a recovery is missing a version, deletions that might affect it wait. They wait for ever if it never returns.
- When a file comes back after its owner's plan was carried out, all of that owner's files are gone through again to find
  the one that is missing. With 100,000 files that takes a while, 500 at a time.
- A plan that was being carried out when the vault was lost begins anew, with the whole silence, as one does whose owner
  came back halfway. What its owner took back in between is given again, because the plan still says so.
