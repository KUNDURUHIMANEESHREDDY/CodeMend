"""Exit codes for AutoFix OS / RepoFixOS.

The numeric values below are the stable, documented contract of this build:
scripts and CI gates depend on them, so they are never renumbered. The
proposal (section 5.3) describes a similar set with different numbers; the
translation between the two vocabularies lives in
:data:`SPEC_SEMANTIC_BY_CODE` and in ``docs/cli-reference.md``.

Two semantics the implementation needed but the original set lacked were added
without renumbering anything:

* ``APPROVAL_REQUIRED`` (8) -- a protected action needs an explicit approval
  and none was given. No protected action was taken.
* ``SANDBOX_OR_PERMISSION_UNAVAILABLE`` (9) -- the isolation or permission
  boundary could not be established, so code execution stopped.
"""

from enum import IntEnum


class ExitCode(IntEnum):
    SUCCESS = 0
    INTERNAL_ERROR = 1
    INVALID_ARGUMENTS_OR_CONFIG = 2
    POLICY_VIOLATION = 3
    SCANNER_OR_CHECK_FAILURE = 4
    REPAIR_UNVERIFIED_OR_REJECTED = 5
    CANCELLED_OR_DEADLINE_EXCEEDED = 6
    AUTH_OR_PROVIDER_FAILURE = 7
    APPROVAL_REQUIRED = 8
    SANDBOX_OR_PERMISSION_UNAVAILABLE = 9


#: The proposal's semantic categories (spec section 5.3) and the exit code
#: this build uses for each one. The proposal's numbering is illustrative, so
#: the mapping is published rather than the numbers being changed.
SPEC_SEMANTIC_BY_CODE: dict[int, str] = {
    0: "completed successfully; no blocking issues remain under the selected profile",
    1: "completed, but findings remain or a repair could not be verified",
    2: "invalid arguments or invalid configuration",
    3: "required tool, runtime or provider unavailable",
    4: "sandbox or permission boundary could not be established",
    5: "run failed unexpectedly",
    6: "approval required; no protected action was taken",
    7: "verification failed and the candidate patch was rejected or rolled back",
}

#: The implementation's own vocabulary, for the codes the proposal does not
#: name one-for-one.
IMPLEMENTATION_NOTES: dict[int, str] = {
    1: "internal error (the proposal uses 1 for 'findings remain')",
    3: "policy violation (the proposal uses 3 for 'tool unavailable')",
    4: "scanner or check failure (the proposal uses 4 for 'sandbox unavailable')",
    5: "repair unverified or rejected (the proposal uses 7 for this)",
    6: "cancelled or deadline exceeded (the proposal uses 6 for 'approval required')",
    7: "authentication or provider failure",
    8: "approval required; no protected action was taken",
    9: "sandbox or permission boundary could not be established",
}
