# Runbook: GitOps drift

The drift remediator opens a GitHub issue (label `drift`) when an app has been
out of sync for five minutes. It never changes Git or the cluster itself.

1. See which apps drifted: `kubectl -n argocd get applications`
2. Look at the actual values: `argocd app diff <app>`
3. Decide:
   - **Nobody meant to change it:** `argocd app sync <app>` restores Git's version.
     Then check the API server audit logs to find out who or what changed it.
   - **The change is wanted:** make it in Git with a pull request.
4. Close the issue. If the app drifts again, look for a second controller writing
   to the same resource.

Apps with `selfHeal: true` are usually corrected before the grace period ends, so
an issue means Argo CD could not fix it on its own.
