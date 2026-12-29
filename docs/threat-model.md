# Threat model

What the system defends against, what it does not, and where each defence is tested. Test names are in
[`server/tests`](../server/tests) unless another file is named.

## What it protects

1. A file that was accepted can be read back, unchanged, while enough of its pieces exist.
2. Only its owner, admins and the people it was shared with can read it, or learn that it exists.
3. What happened to it can be shown later, to someone who does not trust the vault's database.

## Failures and attacks

| What happens | What stops it | Test |
| --- | --- | --- |
| A disk changes a bit | Every file on a node is named by its SHA-256 and re-read on a schedule | `test_damage_is_found_repaired_and_recorded` |
| The vault's own disk changes an upload before it is stored | It is hashed again after it was cut into pieces, and refused if it is not what arrived | `test_an_upload_that_went_bad_on_this_server_is_refused_not_stored` |
| The disk of a node is stolen, or whoever runs it looks | Files are encrypted with keys that no node can open. Names, descriptions and fingerprints are not | `test_no_node_sees_what_is_in_a_file` |
| Encrypted pieces are changed, swapped or cut off | They do not open, and the original's digest is checked as well | `test_any_change_is_noticed`, `test_chunks_cannot_be_swapped_or_left_out` |
| Someone changes a file's key in the database | It opens only with this vault's key and for this content. Nothing is handed out | `test_a_key_that_was_changed_in_the_catalogue_gives_nothing` |
| A few bytes unpack to gigabytes | Opening stops at the size on record | `test_no_more_comes_out_than_was_put_in` |
| One person fills all the room | A limit for each person, `AFTERLIFE_ROOM_PER_PERSON`, off unless set. `afterlife site` sets 50 MB | `test_one_person_cannot_take_all_the_room`, `test_uploads_at_the_same_time_do_not_get_past_the_limit` |
| A node lies about a file it lost | The vault can fetch the bytes and hash them itself, and always does before serving | `test_the_vault_checks_bytes_itself_when_asked` |
| As many nodes disappear as the policy allows | Any `k` pieces rebuild the file | `test_reads_survive_exactly_the_losses_the_policy_promises` |
| The database is lost | It is rebuilt from the nodes and a backup of the vault's key | `test_a_vault_from_its_first_day_to_its_worst` |
| The vault and its key are lost | A recovery kit on every node, encrypted to a key on paper | `test_one_key_and_the_nodes_bring_back_everything`, [`smoke.py`](../deploy/smoke.py) |
| A node plants a recovery kit of its own making | A kit ends in a code that takes the recovery key or the vault's own files to compute | `test_a_node_cannot_plant_a_kit` |
| A recovery key was replaced, perhaps because someone saw it | Every older kit is deleted from the nodes, and a vault that was recovered with the old key asks for a new one | `test_a_key_that_was_replaced_stays_replaced`, `test_a_replaced_key_does_not_come_back_into_use` |
| A new recovery key is lost before anyone wrote it down | The old one works until somebody confirms having the new one | `test_the_old_key_works_until_someone_has_the_new_one` |
| Two people replace the recovery key at the same moment | Each answer names the key it carries, and only the newest can be confirmed | `test_a_new_key_comes_with_its_own_name` |
| Someone begins a new vault on the nodes of a lost one | `afterlife init` refuses, and a vault deletes kits only where its own history is vouched for | `test_a_new_vault_does_not_begin_on_the_nodes_of_a_lost_one`, `test_the_kits_of_another_vault_are_left_alone` |
| A node claims to have the recovery kit | The vault reads it back before it counts | `test_a_node_that_only_says_it_has_the_kit_does_not_count` |
| A node was away when the kits were handed out | It gets one as soon as it is back, even if enough others have it | `test_a_node_that_was_away_gets_the_kit_as_soon_as_it_is_back` |
| A right is taken away, and the vault is lost a moment later | It is on the nodes before the answer is sent, and the answer says if it is not | `test_taking_something_away_is_on_record_at_once` |
| Nodes offer a recovery an older history than there was | The kit says how long it was at least | `test_a_history_older_than_the_kit_is_not_believed` |
| Someone else signs in while files are being uploaded in the same browser | Uploads belong to the person who began them, and the vault refuses them from anyone else | `test_an_upload_is_only_taken_from_the_person_who_began_it`, [`console.spec.ts`](../web/e2e/console.spec.ts) |
| A stranger reads the metrics | They need a token of their own, and name no files or people | `test_metrics_need_their_own_token`, `test_metrics_give_nothing_away` |
| Someone edits the database, with the signing key in hand | The nodes hold signatures over the earlier history | `test_a_flawless_rewrite_of_history_is_still_caught` |
| Nodes were exchanged before the database was lost | The ledger records who the witnesses are, and recovery needs enough of those too | `test_recovery_asks_the_nodes_that_were_witnesses_not_only_those_it_is_given` |
| A faulty node says that it holds a good copy, so that the last one is deleted | The vault fetches and hashes what remains before it deletes | `test_a_node_cannot_have_the_last_good_copy_deleted_by_claiming_to_have_one` |
| One hostile node during recovery | Histories count only if the vault signed them. A conflict stops recovery instead of being guessed away | `test_one_lying_node_cannot_stop_or_win_a_recovery` |
| The key for Groq gets out | It stays on the server. No page, answer or log contains it | `test_the_key_goes_to_groq_and_into_nothing_else` |
| The language model that reads questions is wrong, or is tricked by what someone calls themselves | It can only fill in a search form, which is checked. The catalogue searches, and shows nobody more than they may see. The model hears only of people whose files the asker can see | `test_a_name_cannot_give_the_model_orders`, `test_the_rules_step_in_when_the_model_is_of_no_use`, `test_only_those_whose_files_someone_can_see_are_mentioned` |
| A guess at someone else's asset ID | "Not yours" and "does not exist" give the same answer | `test_private_means_indistinguishable_from_absent` |
| An upload used to learn whether a file is already here | Nothing in the answer, the history or the timestamps differs, and people do not share pieces | `test_a_second_owner_cannot_tell_that_the_file_was_here_before`, `test_people_do_not_share_so_nobody_learns_what_others_have` |
| An uploaded web page tries to act as the console | Files are always sent as downloads, with a policy that allows no scripts | `test_stored_files_can_never_act_as_part_of_the_site` |
| A stranger who asked for an account uses the key before anyone approved it | Until an admin approves, the key belongs to no account and opens nothing | `test_a_key_opens_nothing_until_an_admin_approves_it` |
| A stranger asks for accounts to learn who has one | A name that is taken is not refused. Only the admin sees the clash | `test_asking_does_not_tell_who_has_an_account` |
| A stranger asks for an account under the name of someone the admin expects | Each request has a code. The visitor sees it, and the admin is asked to check it before approving | `test_two_visitors_with_the_same_name_can_be_told_apart` |
| What strangers wrote about themselves stays for ever | It is deleted with the answer, or after 14 days, and never enters the ledger | `test_what_a_visitor_wrote_goes_after_a_while_even_if_nobody_else_asks`, `test_the_vault_keeps_no_key_and_the_ledger_no_name` |
| Someone guesses a password | Ten wrong ones for an address in 15 minutes, counted for all vaults together and before each is checked. Then even the right one is refused. The access key still works | `test_guessing_stops_after_a_few_tries_and_the_key_still_works`, `test_many_guesses_at_the_same_moment_are_all_counted` |
| The database is stolen, and with it the passwords | Each is stored with scrypt and a salt of its own, 32 MB of memory for every guess. Weak ones can still be found | `test_a_password_is_stored_only_as_a_slow_hash_and_never_in_the_history` |
| Sign-in is used to learn who has an account | A wrong password, an unknown address and a suspended person get the same answer after the same work | `test_a_wrong_password_an_unknown_address_and_a_suspended_person_look_alike`, `test_an_unknown_address_costs_as_much_work_as_a_known_one` |
| Someone sits down at a browser that was left open and takes the account | Changing the password takes the current one or the access key | `test_an_open_browser_is_not_enough_to_take_over_an_account` |
| A password link is found later | It works once, for 24 hours, and not after a newer link, a new password, a new key or a suspension. The secret is in the part of the address that browsers do not send | `test_a_link_from_an_admin_sets_a_new_password_once`, `test_a_link_stops_working_when` |
| An old password comes back with a recovery | The history says that it was changed, never what it was. The old one is dropped | `test_a_password_changed_after_the_kit_was_made_does_not_come_back_as_the_old_one` |
| Another website uses a signed-in browser | Strict same-site cookies and an origin check | `test_another_website_cannot_use_a_signed_in_browser` |
| A zip that unpacks to terabytes, or outside its folder | Limits on size, count and ratio, and no path may leave the folder | `test_environments.py` |
| A vault dies in the middle of an upload | The sender repeats it at another vault, and it is there exactly once | `test_an_upload_survives_the_vault_that_was_storing_it`, [`smoke_shared.py`](../deploy/smoke_shared.py) |
| A vault freezes, is taken for dead, and wakes up | What it had reserved is gone, so it cannot say that something is stored which is not | `test_an_upload_by_a_vault_that_is_taken_for_dead_is_never_falsely_acknowledged` |
| A vault decides to delete a file, freezes, and wakes after someone has stored it again | The node has given the copy a new tag, and refuses | `test_a_deletion_from_a_vault_that_froze_does_not_undo_a_newer_upload` |
| A vault with another signing key joins | It refuses to start | `test_all_sign_with_the_same_key_or_do_not_start` |
| A withdrawn file comes back with an old node or an old backup | The withdrawal is in the ledger and is applied to whatever returns | `test_a_node_restored_from_an_old_backup_gives_up_what_was_withdrawn` |
| A capsule is altered | Its contents list is signed, and every file must be on it | `test_the_capsule_verifier_notices_every_kind_of_tampering` |
| An altered capsule is given to `afterlife rebuild` | It is checked before anything in it runs | `test_a_project_is_rebuilt_from_a_capsule` |
| A vault brings in witnesses of its own making | Most of the nodes your browser knew before must sign as well | [`trust.test.ts`](../web/src/lib/trust.test.ts) |
| A node in the Docker setup is taken over | It can reach the vault, but no other node | [`smoke.py`](../deploy/smoke.py) |

| Files are passed on although their owner is alive | Months of silence, then a waiting time, and signing in stops it. No order of events may cut that time short | `test_nothing_is_passed_on_unless_the_owner_had_the_whole_waiting_time_to_stop_it` |
| The vault was switched off for a year, its clock jumps ahead, or the owner was suspended | Time in which the owner could not sign in is not silence. A pause of the vault counts for ten minutes at most, however long it was | `test_time_without_a_vault_is_not_silence`, `test_a_pause_counts_for_ten_minutes_at_most`, `test_a_clock_that_goes_back_and_forth_starts_nothing`, `test_somebody_who_cannot_sign_in_is_not_silent` |
| An heir says that the owner is gone, to get the files sooner | Only the people whom the owner named can, only together if the owner wants that, and it goes on record. The waiting time still runs | `test_only_those_who_were_named_have_a_say`, `test_enough_trusted_people_start_it_and_the_owner_can_still_stop_it` |
| Someone learns from a plan what they, or others, will get | Only its owner and the admins can see it. Those who are trusted see that they are, and how many agree | `test_the_api_tells_each_person_only_their_part` |
| The vault is lost, and with it everyone's wishes | The whole plan is in the ledger, as numbers, and a recovery puts it back | `test_a_plan_survives_the_loss_of_the_vault` |
| Someone finds one card of a locked file | Fewer cards than needed say nothing about the key, not even a part of it | [`slip39.test.ts`](../web/src/lib/slip39.test.ts) |
| This project is gone when a locked file is needed | A page that was saved with the file opens it without internet. File and cards follow public standards, and each card says how to open the file with other programs | [`open.spec.ts`](../web/e2e/open.spec.ts), [`seal.test.ts`](../web/src/lib/seal.test.ts) |

## What it does not protect against

- **Being wrong about a death.** Nobody can prove one to a computer. Someone who does not sign in for the whole silence and
  the whole waiting time, in hospital or without their key, is taken for gone. Their heirs can then read files, but
  not change or delete them. Longer times make this less likely, and later.
- **A clock that is wrong on the day of a dated gift.** A gift for a date opens when the vault's clock says so. Whoever runs
  the vault can set that clock, but can read the files anyway.
- **The people who run the nodes.** Nodes hold plain originals. Anyone with access to a node's disk can read them. Lock a
  file [with cards](architecture.md#a-file-can-be-locked-with-cards) before adding it, and they cannot.
- **Groq reading your questions, if you turn that on.** Whoever chooses *Ask* sends the question to Groq, a company in the
  United States, with the date, their first name and those of up to 12 people whose files they can see. If two of these have
  the same first name, it is their whole names. The page says so before, and the server sends nothing for a page that did
  not. Files, results and the list of titles stay in the vault, but whatever someone types into a question goes along. [Groq
  says](https://console.groq.com/docs/your-data) that it does not keep questions, except for up to 30 days to look into
  errors or abuse. You can switch that off in its settings. Without a key nothing is sent, and searching without *Ask* never
  sends anything.
- **A stolen access key.** Whoever has it is that person, for everything: they can read and delete files, change a plan, or
  say in their name that someone else is gone. A new key, from an admin, ends that at once. The ledger shows what was done.
- **Lost cards.** If fewer are left than it takes, a locked file stays locked for ever. Nothing here can open it.
- **A website that was tampered with while a file is being locked.** The page that locks it comes from the vault. For the
  greatest secrets, make the file and the cards with other programs that follow the same standards, offline.
- **An opening page that somebody replaced.** It is an ordinary file, and a false one could pass on the words that people
  type. Get it from this website or from someone you trust, and type the words on a computer without internet. The same
  goes for the address on the cards, which may belong to somebody else by then.
- **The loss of the database of `afterlife site`.** There the nodes and the catalogue are in the same place, so the promises
  about lost nodes and a lost database do not hold. The site says so to everyone who asks for an account.
- **A stolen node secret.** It opens everything on that node to anyone who can reach it. In the Docker setup all five
  share one secret and rely on their separate networks. On separate machines, give each its own.
- **An operator who controls the vault and a node.** Together they can show different histories to different people.
  Someone who kept an earlier checkpoint will notice. Someone who never looked before cannot.
- **A vault that lies to your browser.** The console checks signatures itself, but the checking code came from the
  same vault. For evidence that does not depend on it, export a capsule and check it with a `verify.py` and a vault
  key obtained some other way. `afterlife rebuild --vault-key` checks against such a key too.
- **One vault that was taken over, among several.** Each has the signing key and the secrets of all nodes, so more vaults
  are more places to break into.
- **Losing every copy at once.** Five containers on one computer share one disk and one power cable.
- **Losing the recovery key, `vault-key.pem` and the database together.** Files stay on the nodes, but the vault will
  not adopt a history it cannot prove it signed.
- **Someone with the recovery key and a kit.** Together they give the vault's signing key and the hashes of the access
  keys, and the email addresses and slow hashes of the passwords. Any node can keep an old kit that it was told to
  delete, so a key that was replaced is still worth guarding. Reading files also takes the secrets of the nodes.
- **Copies someone already downloaded.** Withdrawal cannot reach them.
- **An admin who turns on people.** Admins can make a password link or a new key for anyone, and so sign in as them. The
  history shows that they did, and it cannot be taken back.
- **An address that belongs to someone else.** The vault sends no emails, so it never checks an address. It is only a
  name to sign in with. There is no second step at sign-in either.
- **A busy attacker.** Passwords have a limit on wrong tries, but whoever knows an address can use the tries up, and its
  owner then needs the access key for a while. Access keys are long and random, so guessing them is hopeless. Flooding
  sign-in or uploads is not prevented. Put a reverse proxy in front. If account requests are on, one visitor can
  fill the 100 places in the queue, and nobody else can ask until an admin declines some or 14 days pass.

## What other users can see by design

- Everyone who can sign in sees how many ledger entries there are and when each was added. Entries about assets they
  cannot read show only a hash.
- After a recovery, everyone sees how many versions have not been found yet, but not whose they are.
- A manifest goes whole to everyone who may read the asset. Related assets are listed in it by ID. The console
  hides links to assets a reader cannot open, but the downloaded manifest still contains the IDs.
- Archivists see the names of everyone who can be shared with. Only admins see roles.
- Admins see from the ledger who has a plan to pass files on, who is named in it, and for which assets, by number. Once a
  waiting time runs, *People* shows them whose, so that they can ask.

## Running archived software

This is the riskiest thing the system does, so it is off unless the operator turns it on.

| Setting | What runs | Isolation |
| --- | --- | --- |
| Default | Nothing | |
| `AFTERLIFE_REBUILDS=docker` | Any project, when its owner asks | Container with no network, no capabilities, read-only root, 512 MB, 128 processes, a time limit |
| `AFTERLIFE_TRUSTED_REBUILDS` | Only archives with a listed SHA-256 | **None.** Runs as the vault's own account |

A container is not a perfect wall. For projects from people you have reason to fear, use a separate machine.
