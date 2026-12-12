"""Replay both action lists with the publisher's comparator and verify the saved state."""
import contextlib,io,json,sys
from resources_servers.workplace_assistant import app as gym
from resources_servers.workplace_assistant.utils import execute_actions_and_reset_state,is_correct
def score(ref,evidence):
    actions=evidence['actions']
    if any(a['name'] not in ref['tools'] for a in actions):raise ValueError('unexpected action')
    with contextlib.redirect_stdout(io.StringIO()):
        replay=gym._export_tool_env(execute_actions_and_reset_state(actions))
        if replay!=evidence['state']:raise ValueError('state replay mismatch')
        return int(is_correct(actions,ref['ground_truth'],None))
if __name__=='__main__':print(score(*json.load(sys.stdin)))
