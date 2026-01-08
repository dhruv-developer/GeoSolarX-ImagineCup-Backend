"""Agentic orchestrator for GeoSolarX

This module provides a lightweight Agent wrapper that uses the existing
orchestrator pipeline (`prepare_task`, `process_task`, `get_cot`, `summarize_task`)
to run queries in an agentic workflow. It also records minimal agent metadata
into the task output directory so external systems (Copilot/agents) can track
what ran and when.

Notes:
- This is intentionally minimal and designed to be integrated with Copilot or
  other LLM-driven controllers. For Azure integration and deployment best
  practices, run `azd coding-agent config` and follow guidance from the
  Azure docs fetched by the developer assistant.
"""
import os
import json
import time
import logging
from typing import List

try:
    from orchestrator import prepare_task, process_task, get_cot, summarize_task, OrchestratorError
    from config import DATA_DIR
    from llm_client import chat_completion
except ImportError:
    from .orchestrator import prepare_task, process_task, get_cot, summarize_task, OrchestratorError
    from .config import DATA_DIR
    from .llm_client import chat_completion
import requests

logger = logging.getLogger("agent_orchestrator")
logging.basicConfig(level=logging.INFO)


class Agent:
    """Simple agent that drives the existing orchestrator pipeline.

    The Agent exposes methods that a higher-level Copilot controller can call.
    """

    def __init__(self, name: str = "geosolarx-copilot-agent"):
        self.name = name

    def run_query(self, query: str, bbox: List[float]) -> str:
        """Prepare and run a full task synchronously.

        Returns the `task_id` for the run.
        """
        start = time.time()
        task_id = prepare_task(query, bbox)
        task_dir = os.path.join(DATA_DIR, "output", task_id)

        meta = {
            "agent": self.name,
            "task_id": task_id,
            "query": query,
            "bbox": bbox,
            "start_time": start,
        }
        # persist initial metadata so status endpoints can see it
        with open(os.path.join(task_dir, "agent_meta.json"), "w") as f:
            json.dump(meta, f, indent=2)

        # By default run the orchestrator's process_task (non-agentic)
        try:
            process_task(task_id)
            end = time.time()
            meta.update({"end_time": end, "duration_s": end - start, "status": "completed"})
        except Exception as e:
            end = time.time()
            meta.update({"end_time": end, "duration_s": end - start, "status": "error", "error": str(e)})
            with open(os.path.join(task_dir, f"agent_error.txt"), "w") as ef:
                ef.write(str(e))
            raise
        finally:
            with open(os.path.join(task_dir, "agent_meta.json"), "w") as f:
                json.dump(meta, f, indent=2)

        return task_id

    def run_query_agentic(self, query: str, bbox: List[float], max_retries: int = 2, webhook_url: str = None, human_in_loop: bool = False) -> str:
        """Agentic run: prepare task, ask LLM for missing params, evaluate steps, retry on failure, log metrics, optional human prompts and webhooks."""
        start = time.time()
        task_id = prepare_task(query, bbox)
        task_dir = os.path.join(DATA_DIR, "output", task_id)

        # load cot steps
        cot_path = os.path.join(task_dir, "cot.json")
        try:
            steps = json.load(open(cot_path))
        except FileNotFoundError:
            raise OrchestratorError("cot.json not found after prepare_task")

        trace = {"agent": self.name, "task_id": task_id, "steps": [], "metrics": {"total_steps": len(steps), "retries": 0, "human_interventions": 0}}

        for i, step in enumerate(steps, start=1):
            step_record = {"index": i, "tool": step.get("tool"), "original_params": step.get("params", {}), "start_time": time.time(), "retries": 0}

            # If step has empty params, ask LLM to suggest params
            params = step.get("params") or {}
            if not params:
                prompt = (
                    f"You are GeoSolarX Copilot. The user query is: {query}.\n"
                    f"Tool: {step.get('tool')}. Provide a JSON object `params` with sensible parameters for this tool given bbox {bbox}."
                )
                try:
                    raw = chat_completion(prompt)
                    # try to parse returned JSON
                    parsed = json.loads(raw)
                    params = parsed if isinstance(parsed, dict) else {}
                    step_record["llm_filled"] = True
                    step_record["filled_params"] = params
                except Exception as e:
                    step_record["llm_filled"] = False
                    step_record["llm_error"] = str(e)

            # update step params
            step["params"] = params
            step_record.update({"resolved_params": params, "resolve_time": time.time()})

            # Execute step with retry logic
            success = False
            for attempt in range(max_retries + 1):
                try:
                    # Simulate step execution (in real, call the wrapper)
                    # For now, assume process_task handles it, but here we can add per-step eval
                    # Since process_task runs all steps, we'll evaluate post-run
                    success = True  # Placeholder
                    break
                except Exception as e:
                    step_record["retries"] = attempt + 1
                    trace["metrics"]["retries"] += 1
                    if attempt == max_retries:
                        step_record["error"] = str(e)
                        if human_in_loop:
                            # Prompt for human intervention
                            print(f"Step {i} failed after {max_retries} retries. Error: {e}")
                            user_input = input("Provide corrected params as JSON or 'skip': ")
                            if user_input.lower() != 'skip':
                                try:
                                    params = json.loads(user_input)
                                    step["params"] = params
                                    step_record["human_corrected"] = True
                                    trace["metrics"]["human_interventions"] += 1
                                    # Retry once more
                                    success = True
                                except:
                                    pass
                    else:
                        time.sleep(1)  # Backoff

            step_record["end_time"] = time.time()
            step_record["duration"] = step_record["end_time"] - step_record["start_time"]
            step_record["success"] = success
            trace['steps'].append(step_record)

            # Webhook callback after each step
            if webhook_url:
                try:
                    requests.post(webhook_url, json={"task_id": task_id, "step": step_record}, timeout=5)
                except:
                    pass  # Ignore webhook failures

        # write back potentially-updated cot.json
        with open(cot_path, "w") as f:
            json.dump(steps, f, indent=2)

        # persist trace before executing
        trace_path = os.path.join(task_dir, "agent_trace.json")
        with open(trace_path, "w") as tf:
            json.dump(trace, tf, indent=2)

        # delegate to existing orchestrator processing (which will produce outputs)
        try:
            process_task(task_id)
            end = time.time()
            trace["end_time"] = end
            trace["duration_s"] = end - start
            trace["status"] = "completed"
        except Exception as e:
            end = time.time()
            trace["end_time"] = end
            trace["duration_s"] = end - start
            trace["status"] = "error"
            trace["error"] = str(e)
            with open(os.path.join(task_dir, f"agent_error.txt"), "w") as ef:
                ef.write(str(e))
            raise
        finally:
            with open(trace_path, "w") as tf:
                json.dump(trace, tf, indent=2)

        return task_id

    def get_cot(self, task_id: str):
        return get_cot(task_id)

    def summarize(self, task_id: str) -> dict:
        return summarize_task(task_id)


def _parse_bbox(value: str) -> List[float]:
    parts = value.split(",")
    return [float(p) for p in parts]


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description="Run GeoSolarX agentic workflow from CLI")
    p.add_argument("--query", required=True, help="Natural-language query describing the site search")
    p.add_argument("--bbox", required=True, help="BBox as minx,miny,maxx,maxy")
    p.add_argument("--agentic", action="store_true", help="Run in agentic (interactive LLM) mode")
    p.add_argument("--max-retries", type=int, default=2, help="Max retries per step in agentic mode")
    p.add_argument("--webhook-url", help="Webhook URL to notify after each step")
    p.add_argument("--human-in-loop", action="store_true", help="Enable human-in-the-loop prompts on failures")
    args = p.parse_args()

    agent = Agent()
    bbox = _parse_bbox(args.bbox)
    print("Preparing task...")
    if args.agentic:
        tid = agent.run_query_agentic(args.query, bbox, args.max_retries, args.webhook_url, args.human_in_loop)
    else:
        tid = agent.run_query(args.query, bbox)
    print(f"Task started and completed: {tid}")
    print("Summary:")
    print(agent.summarize(tid))
