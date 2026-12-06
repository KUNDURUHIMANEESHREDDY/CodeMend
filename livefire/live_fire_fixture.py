"""LIVE-FIRE FIXTURE for the CodeMend advisory reviewer. Not application code.

This file exists to verify that the advisory PR reviewer posts one batched
COMMENT review with inline findings and a neutral check run. It contains
deliberately risky patterns. Do not merge.
"""
import subprocess


def run_plugin(user_input):
    result = eval(user_input)
    subprocess.run("echo " + user_input, shell=True)
    return result
