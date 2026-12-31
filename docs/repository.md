# Local Git worktrees

Use a trusted local repository with at least one commit and Git for Windows on PATH. Run from the installation folder.

```powershell
.\mananbot.cmd --root C:\project run --isolate "Add tests covering the empty input case"
.\mananbot.cmd --root C:\project run --isolate --checkpoint "Add tests covering the empty input case"
```

Each invocation starts a new branch named `mananbot/<id>` at the project's committed HEAD. The task sees its own checkout. Your original working files, untracked files and staged changes stay in the original checkout. Commit any changes you need in the task before starting it.

The worktree is kept under the installation's `.mananbot\worktrees`. When that location is inside the source project, the worktree goes in a sibling folder named `.mananbot-worktrees`. Git also records the branch and linked checkout in the source repository's Git metadata. Review the available disk space before checking out large projects. The worktree may contain sensitive project files in plaintext. Take care when moving the application to another computer.

## Checkpoints

The optional checkpoint makes a local, unsigned Git commit on the new branch. Only paths supplied by the task's file editing tools are candidates. The commit takes their current contents, so avoid editing those files concurrently. Additional files produced by shell commands, deletions and unrelated staged changes are excluded. Private paths, Git-ignored files, links, already staged target files and moved branches can prevent checkpointing. Inspect the checkout if an operation fails. A failed commit may leave the selected files staged.

The checkpoint uses a local mananbot author identity. The helper disables Git hooks and automatic maintenance, ignores global Git configuration and disables protocol transport. Checkpoints never push or open pull requests. The helper targets ordinary local projects. Use manual Git commands for custom filters, partial or sparse checkouts, LFS, signed commits and submodules. Review all changes and run your normal checks before merging.

## Review and keep your work

```powershell
git -C C:\project worktree list
```

Substitute the printed worktree path and branch name below. Check both the working changes and any checkpoint commit.

```powershell
git -C <worktree-path> status --short
git -C <worktree-path> diff HEAD
git -C C:\project diff HEAD...<task-branch>
```

The worktree remains available for review even if the task fails. To integrate a checkpoint, first check that the original checkout is clean and on the intended branch. Then review and merge or cherry-pick it in your Git client. Before moving the application, remove any clean worktrees you no longer need with `git -C C:\project worktree remove <worktree-path>` after verifying that your work is saved. The branch remains available.

A worktree shares Git history with the source project. It provides no operating system sandbox. Explicitly approved desktop and shell actions can still affect other files or communicate over the network.
