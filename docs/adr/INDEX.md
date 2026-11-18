# Where the code cited an ADR

Each code site below cited an ADR before citations left the code.

| File | Where | ADR |
|---|---|---|
| `src/chemchi/build/core.py` | `_align` | [0012](0012-the-fragment-placement-runs-on-rdmolalign.md) |
| `src/chemchi/build/core.py` | `_one_pick_placement` | [0012](0012-the-fragment-placement-runs-on-rdmolalign.md) |
| `src/chemchi/build/core.py` | `module` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/build/embed.py` | `module` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/build/ensemble.py` | `module` | [0027](0027-a-unimolecular-reaction-starts-from-its-conformers.md), [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/build/enumeration.py` | `module` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/build/molecule.py` | `module` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/build/screen.py` | `_conformers` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md) |
| `src/chemchi/build/screen.py` | `module` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md), [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/build/screen.py` | `species_forms` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md) |
| `src/chemchi/build/reactivity.py` | `module` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/build/smiles.py` | `module` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/cli/commands/__init__.py` | `build_parser` | [0054](0054-the-packages-layers.md) |
| `src/chemchi/cli/commands/_shared.py` | `root_environment` | [0009](0009-the-per-root-env-file-also-resolves-chemchis-own-binary.md), [0025](0025-the-env-file-is-found-from-the-root-upward.md) |
| `src/chemchi/cli/commands/build.py` | `build_fragment` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/cli/commands/derive.py` | `_read_orca` | [0010](0010-derive-takes-a-crest-or-xtb-source-for-an-orca-job.md) |
| `src/chemchi/cli/commands/dock.py` | `module` | [0060](0060-the-docking-is-named-by-its-pair.md) |
| `src/chemchi/cli/commands/propose.py` | `_prior_candidates` | [0059](0059-the-consent-block-records-explicitness-not-approval.md) |
| `src/chemchi/cli/commands/propose.py` | `_resolved` | [0023](0023-the-start-pool-and-the-push-chosen-start.md) |
| `src/chemchi/cli/commands/propose.py` | `add_arguments` | [0059](0059-the-consent-block-records-explicitness-not-approval.md) |
| `src/chemchi/cli/commands/propose.py` | `module` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/cli/commands/run.py` | `_run_environment` | [0005](0005-a-per-root-environment-file-for-run.md), [0025](0025-the-env-file-is-found-from-the-root-upward.md) |
| `src/chemchi/cli/commands/view.py` | `read_view` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md) |
| `src/chemchi/core/cache.py` | `module` | [0037](0037-the-parser-cache-is-keyed-by-its-source.md), [0056](0056-the-parser-cache-is-versioned-json.md) |
| `src/chemchi/core/candidates.py` | `module` | [0059](0059-the-consent-block-records-explicitness-not-approval.md) |
| `src/chemchi/core/chain.py` | `Plan.__init__` | [0028](0028-a-finished-search-can-supply-the-pool.md) |
| `src/chemchi/core/cheap.py` | `module` | [0034](0034-the-cheap-status-reads-the-log-tail.md) |
| `src/chemchi/core/consent.py` | `module` | [0059](0059-the-consent-block-records-explicitness-not-approval.md) |
| `src/chemchi/core/consent.py` | `report` | [0059](0059-the-consent-block-records-explicitness-not-approval.md) |
| `src/chemchi/core/discovery.py` | `module` | [0033](0033-a-job-is-its-input-file.md) |
| `src/chemchi/core/dispatch.py` | `module` | [0054](0054-the-packages-layers.md) |
| `src/chemchi/core/draft.py` | `module` | [0044](0044-a-draft-is-a-new-job-directory.md) |
| `src/chemchi/core/edit.py` | `bond_changes` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/core/edit.py` | `module` | [0043](0043-a-geometry-edit-returns-new-atoms.md) |
| `src/chemchi/core/envfile.py` | `module` | [0005](0005-a-per-root-environment-file-for-run.md) |
| `src/chemchi/core/envfile.py` | `root_environment` | [0009](0009-the-per-root-env-file-also-resolves-chemchis-own-binary.md), [0025](0025-the-env-file-is-found-from-the-root-upward.md) |
| `src/chemchi/core/explore_document.py` | `module` | [0054](0054-the-packages-layers.md) |
| `src/chemchi/core/explore_kept.py` | `module` | [0054](0054-the-packages-layers.md) |
| `src/chemchi/core/explore_plan.py` | `_accepted_searches` | [0059](0059-the-consent-block-records-explicitness-not-approval.md) |
| `src/chemchi/core/explore_plan.py` | `_make_reference` | [0028](0028-a-finished-search-can-supply-the-pool.md) |
| `src/chemchi/core/explore_plan.py` | `_plan_one` | [0027](0027-a-unimolecular-reaction-starts-from-its-conformers.md) |
| `src/chemchi/core/explore_plan.py` | `_pool_specs` | [0028](0028-a-finished-search-can-supply-the-pool.md) |
| `src/chemchi/core/explore_plan.py` | `_read_supplied_search` | [0028](0028-a-finished-search-can-supply-the-pool.md) |
| `src/chemchi/core/explore_plan.py` | `_record_consent` | [0059](0059-the-consent-block-records-explicitness-not-approval.md) |
| `src/chemchi/core/explore_plan.py` | `_verify_dock_partners` | [0060](0060-the-docking-is-named-by-its-pair.md) |
| `src/chemchi/core/explore_plan.py` | `module` | [0027](0027-a-unimolecular-reaction-starts-from-its-conformers.md) |
| `src/chemchi/core/explore_pools.py` | `conf_pool` | [0027](0027-a-unimolecular-reaction-starts-from-its-conformers.md) |
| `src/chemchi/core/explore_pools.py` | `dock_pool` | [0060](0060-the-docking-is-named-by-its-pair.md) |
| `src/chemchi/core/explore_pools.py` | `module` | [0054](0054-the-packages-layers.md) |
| `src/chemchi/core/explore_ranked.py` | `module` | [0061](0061-the-ranked-view-is-owned-output.md) |
| `src/chemchi/core/explore_records.py` | `Request` | [0060](0060-the-docking-is-named-by-its-pair.md) |
| `src/chemchi/core/explore_records.py` | `_write` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md) |
| `src/chemchi/core/explore_records.py` | `consent_shape_ok` | [0059](0059-the-consent-block-records-explicitness-not-approval.md) |
| `src/chemchi/core/explore_records.py` | `module` | [0060](0060-the-docking-is-named-by-its-pair.md) |
| `src/chemchi/core/explore_records.py` | `pose_entries` | [0060](0060-the-docking-is-named-by-its-pair.md) |
| `src/chemchi/core/explore_route.py` | `_held_geometry` | [0031](0031-the-exploration-adds-proton-transfer-and-nested-scans.md) |
| `src/chemchi/core/explore_route.py` | `_run_orca_job` | [0040](0040-the-scan-routes-waits.md) |
| `src/chemchi/core/explore_screen.py` | `_Embedded` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md) |
| `src/chemchi/core/explore_screen.py` | `_Running` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md) |
| `src/chemchi/core/explore_screen.py` | `_keep_interrupt` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md) |
| `src/chemchi/core/explore_screen.py` | `_partner_species` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md) |
| `src/chemchi/core/explore_screen.py` | `_record_screened` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md) |
| `src/chemchi/core/explore_screen.py` | `_record_solvent` | [0059](0059-the-consent-block-records-explicitness-not-approval.md) |
| `src/chemchi/core/explore_screen.py` | `_screen` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md) |
| `src/chemchi/core/explore_screen.py` | `_screened` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md) |
| `src/chemchi/core/explore_screen.py` | `_xtb` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md) |
| `src/chemchi/core/explore_screen.py` | `partner_forms` | [0052](0052-the-product-screen-embeds-in-the-pool-under-a-budget.md) |
| `src/chemchi/core/explore_session.py` | `environment` | [0009](0009-the-per-root-env-file-also-resolves-chemchis-own-binary.md), [0025](0025-the-env-file-is-found-from-the-root-upward.md) |
| `src/chemchi/core/explore_status.py` | `ranked_index` | [0061](0061-the-ranked-view-is-owned-output.md) |
| `src/chemchi/core/explore_status.py` | `route_index` | [0061](0061-the-ranked-view-is-owned-output.md) |
| `src/chemchi/core/explore_summary.py` | `write_route_table` | [0061](0061-the-ranked-view-is-owned-output.md) |
| `src/chemchi/core/geometry.py` | `bond_limit` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/core/geometry.py` | `bonds` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/core/geometry.py` | `module` | [0038](0038-the-drawing-vocabulary.md), [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/core/graph.py` | `module` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/core/job.py` | `Job.__init__` | [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `src/chemchi/core/job.py` | `Job.charge_and_mult` | [0028](0028-a-finished-search-can-supply-the-pool.md) |
| `src/chemchi/core/job.py` | `JobSnapshot` | [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `src/chemchi/core/job.py` | `_Clones` | [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `src/chemchi/core/liveness.py` | `module` | [0036](0036-liveness-reads-proc.md) |
| `src/chemchi/core/orca_input.py` | `whole_system_charge` | [0028](0028-a-finished-search-can-supply-the-pool.md) |
| `src/chemchi/core/parser.py` | `Parser._feed_blocks` | [0039](0039-the-parsers-prefilters.md) |
| `src/chemchi/core/parser.py` | `Parser._process` | [0039](0039-the-parsers-prefilters.md) |
| `src/chemchi/core/paths.py` | `PathPoint` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md) |
| `src/chemchi/core/paths.py` | `_crest_search_is_live` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md) |
| `src/chemchi/core/paths.py` | `_supplied_pool_path` | [0028](0028-a-finished-search-can-supply-the-pool.md) |
| `src/chemchi/core/paths.py` | `live_path` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md) |
| `src/chemchi/core/paths.py` | `module` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md) |
| `src/chemchi/core/paths.py` | `supplied_pool` | [0028](0028-a-finished-search-can-supply-the-pool.md) |
| `src/chemchi/core/pool.py` | `Pose` | [0060](0060-the-docking-is-named-by-its-pair.md) |
| `src/chemchi/core/pool.py` | `module` | [0023](0023-the-start-pool-and-the-push-chosen-start.md), [0027](0027-a-unimolecular-reaction-starts-from-its-conformers.md), [0060](0060-the-docking-is-named-by-its-pair.md) |
| `src/chemchi/core/pool.py` | `pair_label` | [0060](0060-the-docking-is-named-by-its-pair.md) |
| `src/chemchi/core/pool.py` | `pair_union` | [0060](0060-the-docking-is-named-by-its-pair.md) |
| `src/chemchi/core/remote.py` | `module` | [0041](0041-remote-roots-are-a-local-mirror.md) |
| `src/chemchi/core/resolve.py` | `_from_path` | [0028](0028-a-finished-search-can-supply-the-pool.md) |
| `src/chemchi/core/runner.py` | `find_orca` | [0009](0009-the-per-root-env-file-also-resolves-chemchis-own-binary.md) |
| `src/chemchi/core/runner.py` | `find_program` | [0009](0009-the-per-root-env-file-also-resolves-chemchis-own-binary.md) |
| `src/chemchi/core/runner.py` | `module` | [0042](0042-starting-and-stopping-a-job.md) |
| `src/chemchi/core/runner.py` | `resolution_help` | [0009](0009-the-per-root-env-file-also-resolves-chemchis-own-binary.md) |
| `src/chemchi/core/runner.py` | `start_orca` | [0005](0005-a-per-root-environment-file-for-run.md) |
| `src/chemchi/core/runner.py` | `start_program` | [0005](0005-a-per-root-environment-file-for-run.md) |
| `src/chemchi/core/selection.py` | `formula` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/core/selection.py` | `module` | [0046](0046-a-group-is-a-set-and-its-walks.md) |
| `src/chemchi/core/selection.py` | `ring_bonds` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `src/chemchi/core/status.py` | `module` | [0035](0035-status-is-evidence-and-findings-are-separate.md) |
| `src/chemchi/core/steer.py` | `geometry_address` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md) |
| `src/chemchi/core/steer.py` | `module` | [0045](0045-steering-files-between-the-tui-and-the-cli.md) |
| `src/chemchi/shared/skillcheck.py` | `module` | [0054](0054-the-packages-layers.md) |
| `src/chemchi/skill/barrier.md` | `module` | [0006](0006-the-barrier-is-a-single-point-electronic-difference.md), [0007](0007-the-barrier-workflow-deletes-its-temporary-irc.md) |
| `src/chemchi/skill/explore.md` | `module` | [0024](0024-the-exploration-finds-saddles-by-xtb-bond-scans.md) |
| `src/chemchi/tui/app.py` | `ConvergencePlot.__init__` | [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `src/chemchi/tui/app.py` | `ConvergencePlot._series` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md) |
| `src/chemchi/tui/app.py` | `ConvergencePlot._signature_of` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md) |
| `src/chemchi/tui/app.py` | `ConvergencePlot.show_job` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md), [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `src/chemchi/tui/app.py` | `MonitorApp.__init__` | [0054](0054-the-packages-layers.md) |
| `src/chemchi/tui/app.py` | `MonitorApp._apply_discovery` | [0002](0002-remove-a-deleted-job-from-the-jobs-list-live.md) |
| `src/chemchi/tui/app.py` | `MonitorApp._apply_scan` | [0050](0050-the-jobs-pane-stays-linear-in-the-tree.md) |
| `src/chemchi/tui/app.py` | `MonitorApp._publish_view` | [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `src/chemchi/tui/app.py` | `MonitorApp._scan` | [0002](0002-remove-a-deleted-job-from-the-jobs-list-live.md), [0048](0048-the-tui-paints-while-the-first-scan-runs.md) |
| `src/chemchi/tui/app.py` | `MonitorApp._scan.flush` | [0048](0048-the-tui-paints-while-the-first-scan-runs.md) |
| `src/chemchi/tui/app.py` | `MonitorApp._show_label` | [0002](0002-remove-a-deleted-job-from-the-jobs-list-live.md) |
| `src/chemchi/tui/app.py` | `MonitorApp._successor_label` | [0002](0002-remove-a-deleted-job-from-the-jobs-list-live.md) |
| `src/chemchi/tui/app.py` | `MonitorApp._title_geometry` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md) |
| `src/chemchi/tui/app.py` | `MonitorApp.get_driver_class` | [0004](0004-read-the-mouse-in-cells.md) |
| `src/chemchi/tui/app.py` | `MonitorApp.update_detail` | [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `src/chemchi/tui/app.py` | `TextGeometry.show_job` | [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `src/chemchi/tui/cell_driver.py` | `module` | [0004](0004-read-the-mouse-in-cells.md) |
| `src/chemchi/tui/editsession.py` | `EditSession.__init__` | [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `src/chemchi/tui/editsession.py` | `EditSession.live_edit` | [0011](0011-the-pane-keeps-an-ordered-list-of-pending-edits.md) |
| `src/chemchi/tui/editsession.py` | `EditSession.set_group` | [0011](0011-the-pane-keeps-an-ordered-list-of-pending-edits.md) |
| `src/chemchi/tui/editsession.py` | `EditSession.set_picks` | [0011](0011-the-pane-keeps-an-ordered-list-of-pending-edits.md) |
| `src/chemchi/tui/focus.py` | `module` | [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `src/chemchi/tui/jobslist.py` | `JobsList.__init__` | [0002](0002-remove-a-deleted-job-from-the-jobs-list-live.md) |
| `src/chemchi/tui/jobslist.py` | `JobsList.apply_discovery` | [0002](0002-remove-a-deleted-job-from-the-jobs-list-live.md), [0050](0050-the-jobs-pane-stays-linear-in-the-tree.md) |
| `src/chemchi/tui/jobslist.py` | `JobsList.apply_scan` | [0050](0050-the-jobs-pane-stays-linear-in-the-tree.md) |
| `src/chemchi/tui/jobslist.py` | `JobsList.entries` | [0050](0050-the-jobs-pane-stays-linear-in-the-tree.md) |
| `src/chemchi/tui/jobslist.py` | `JobsList.remove` | [0002](0002-remove-a-deleted-job-from-the-jobs-list-live.md) |
| `src/chemchi/tui/jobslist.py` | `JobsList.successor` | [0002](0002-remove-a-deleted-job-from-the-jobs-list-live.md) |
| `src/chemchi/tui/jobtree.py` | `folder_of` | [0050](0050-the-jobs-pane-stays-linear-in-the-tree.md) |
| `src/chemchi/tui/pacer.py` | `module` | [0047](0047-the-text-panes-frame-pacer.md) |
| `src/chemchi/tui/scan.py` | `gone_from_disk` | [0002](0002-remove-a-deleted-job-from-the-jobs-list-live.md) |
| `src/chemchi/tui/scan.py` | `job_on_disk` | [0002](0002-remove-a-deleted-job-from-the-jobs-list-live.md) |
| `src/chemchi/tui/scan.py` | `module` | [0048](0048-the-tui-paints-while-the-first-scan-runs.md), [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `src/chemchi/tui/scan.py` | `new_and_gone` | [0002](0002-remove-a-deleted-job-from-the-jobs-list-live.md) |
| `src/chemchi/tui/viewdoc.py` | `build` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md) |
| `src/chemchi/tui/viewdoc.py` | `module` | [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `tests/test_bond_rule.py` | `module` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `tests/test_commands_read.py` | `test_two_readers_on_two_threads_each_read_their_own_environment_and_tree` | [0049](0049-the-chain-reads-in-process.md) |
| `tests/test_core.py` | `test_only_a_live_crest_search_is_provisional` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md) |
| `tests/test_core.py` | `test_supplied_bond_mol_adapter_preserves_its_contract` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `tests/test_core.py` | `test_the_covalent_bond_rule` | [0058](0058-rdkit-is-a-dependency-and-one-bond-rule.md) |
| `tests/test_explore_consent.py` | `module` | [0059](0059-the-consent-block-records-explicitness-not-approval.md) |
| `tests/test_explore_crest_consent.py` | `module` | [0059](0059-the-consent-block-records-explicitness-not-approval.md) |
| `tests/test_explore_plan.py` | `test_labelled_docking_reuse_checks_partner_provenance` | [0051](0051-a-partners-supplied-pool-feeds-the-docking.md) |
| `tests/test_explore_plan.py` | `test_the_env_file_also_resolves_the_binary` | [0009](0009-the-per-root-env-file-also-resolves-chemchis-own-binary.md) |
| `tests/test_explore_route.py` | `test_deleting_a_job_removes_its_row_live` | [0002](0002-remove-a-deleted-job-from-the-jobs-list-live.md) |
| `tests/test_geometry.py` | `test_the_jobs_list_stays_linear_in_the_job_count` | [0050](0050-the-jobs-pane-stays-linear-in-the-tree.md) |
| `tests/test_geometry.py` | `test_the_jobs_list_stays_linear_in_the_job_count.Counted` | [0050](0050-the-jobs-pane-stays-linear-in-the-tree.md) |
| `tests/test_layers.py` | `module` | [0054](0054-the-packages-layers.md) |
| `tests/test_tui.py` | `test_the_jobs_pane_rebuilds_once_a_pass_ends` | [0050](0050-the-jobs-pane-stays-linear-in-the-tree.md) |
| `tests/test_tui.py` | `test_the_tui_follows_a_running_crest_searchs_conformers.drive` | [0008](0008-a-running-crest-search-is-drawn-live-but-not-as-a-result.md) |
| `tests/test_tui_parts.py` | `test_a_render_while_the_scan_holds_the_job_shows_its_last_snapshot` | [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
| `tests/test_tui_scan.py` | `module` | [0055](0055-the-panes-render-the-jobs-last-published-snapshot.md) |
