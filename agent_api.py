"""Agentic API for GeoSolarX

FastAPI application that exposes the agent orchestrator functionality
as REST endpoints for agentic workflow execution.
"""

import sys
import os
# Add the Backend directory to the path so imports work
sys.path.insert(0, os.path.dirname(__file__))

from fastapi import FastAPI, HTTPException, BackgroundTasks, Depends, Request
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
import json
from openai import OpenAI

from agent_orchestrator import Agent
from config import DATA_DIR

# Initialize Groq client for Llama authentication
groq_client = OpenAI(
    api_key=os.environ.get("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1",
)

async def authenticate_with_llama_cot(request: Request) -> bool:
    """Authenticate requests using Llama Chain of Thought reasoning via Groq."""
    try:
        # Extract request details
        body = await request.body()
        request_data = json.loads(body) if body else {}

        # Create Chain of Thought prompt for Llama
        cot_prompt = f"""You are a security authentication AI using Chain of Thought reasoning.

Analyze this API request for the GeoSolarX solar site analysis system:

Request Details:
- Endpoint: {request.url.path}
- Method: {request.method}
- Query: {request_data.get('query', 'N/A')}
- BBox: {request_data.get('bbox', 'N/A')}
- Agentic Mode: {request_data.get('agentic', 'N/A')}
- Max Retries: {request_data.get('max_retries', 'N/A')}
- Webhook URL: {request_data.get('webhook_url', 'N/A')}
- Human in Loop: {request_data.get('human_in_loop', 'N/A')}

Chain of Thought Reasoning:
1. Is this a legitimate solar site analysis request?
2. Does the query make sense for solar energy site finding?
3. Are the bounding box coordinates reasonable for geographic analysis?
4. Is the request attempting any malicious activity?
5. Should this request be allowed?

Final Answer: Respond with only 'ALLOW' or 'DENY' followed by a brief explanation."""

        # Call Llama via Groq
        response = groq_client.chat.completions.create(
            model="llama3-8b-8192",  # Using Llama 3 8B model
            messages=[
                {"role": "system", "content": "You are a security authentication AI that uses Chain of Thought reasoning to analyze API requests."},
                {"role": "user", "content": cot_prompt}
            ],
            max_tokens=200,
            temperature=0.1  # Low temperature for consistent security decisions
        )

        result = response.choices[0].message.content.strip().upper()

        if result.startswith("ALLOW"):
            print(f"✅ Llama CoT Authentication: ALLOWED - {result}")
            return True
        else:
            print(f"❌ Llama CoT Authentication: DENIED - {result}")
            raise HTTPException(
                status_code=403,
                detail=f"Request denied by AI authentication: {result}"
            )

    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON in request body")
    except Exception as e:
        print(f"Authentication error: {e}")
        # In case of auth system failure, allow the request but log the error
        print("⚠️  Authentication system failed, allowing request")
        return True

agent = Agent()

app = FastAPI(
    title="GeoSolarX Agentic API",
    description="Agentic workflow API for solar site analysis using LLM-driven orchestration with AI-powered authentication",
    version="1.0.0"
)

class QueryRequest(BaseModel):
    """Request model for agentic query execution."""
    query: str = Field(..., description="Natural-language query describing the site search")
    bbox: List[float] = Field(..., description="Bounding box as [minx, miny, maxx, maxy]")
    agentic: bool = Field(False, description="Run in agentic (LLM-driven) mode")
    max_retries: int = Field(2, description="Maximum retries per step in agentic mode")
    webhook_url: Optional[str] = Field(None, description="Webhook URL to notify after each step")
    human_in_loop: bool = Field(False, description="Enable human-in-the-loop prompts on failures")

class TaskResponse(BaseModel):
    """Response model for task submission."""
    task_id: str
    status: str = "accepted"
    message: str = "Task submitted successfully"

class TaskStatus(BaseModel):
    """Response model for task status."""
    task_id: str
    status: str
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    duration_s: Optional[float] = None
    error: Optional[str] = None
    steps_completed: Optional[int] = None
    total_steps: Optional[int] = None

class SummaryResponse(BaseModel):
    """Response model for task summary."""
    task_id: str
    summary: Dict[str, Any]

@app.get("/health")
def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "agent": agent.name}

@app.post("/api/v1/agent/query", response_model=TaskResponse)
async def submit_agentic_query(request: QueryRequest, background_tasks: BackgroundTasks, authenticated: bool = Depends(authenticate_with_llama_cot)):
    """Submit an agentic query for processing.

    This endpoint accepts a natural language query and bounding box,
    then executes the agentic workflow in the background.
    """
    try:
        # Validate bbox format
        if len(request.bbox) != 4:
            raise HTTPException(status_code=400, detail="bbox must contain exactly 4 coordinates: [minx, miny, maxx, maxy]")

        # Add background task for processing
        background_tasks.add_task(
            process_agentic_query,
            request.query,
            request.bbox,
            request.agentic,
            request.max_retries,
            request.webhook_url,
            request.human_in_loop
        )

        # For now, run synchronously since the agent methods are synchronous
        # In production, you'd want to use background tasks or async processing
        task_id = process_agentic_query(
            request.query,
            request.bbox,
            request.agentic,
            request.max_retries,
            request.webhook_url,
            request.human_in_loop
        )

        return TaskResponse(task_id=task_id)

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to submit query: {str(e)}")

def process_agentic_query(query: str, bbox: List[float], agentic: bool, max_retries: int, webhook_url: Optional[str], human_in_loop: bool) -> str:
    """Process the agentic query synchronously."""
    try:
        if agentic:
            task_id = agent.run_query_agentic(query, bbox, max_retries, webhook_url, human_in_loop)
        else:
            task_id = agent.run_query(query, bbox)
        return task_id
    except Exception as e:
        # Log error and re-raise
        print(f"Error processing query: {e}")
        raise

@app.get("/api/v1/agent/status/{task_id}", response_model=TaskStatus)
async def get_task_status(task_id: str):
    """Get the status of an agentic task."""
    try:
        task_dir = os.path.join(DATA_DIR, "output", task_id)
        meta_file = os.path.join(task_dir, "agent_meta.json")
        trace_file = os.path.join(task_dir, "agent_trace.json")

        if not os.path.exists(task_dir):
            raise HTTPException(status_code=404, detail="Task not found")

        # Try to load agent metadata
        status_info = {"task_id": task_id}

        if os.path.exists(meta_file):
            with open(meta_file, "r") as f:
                meta = json.load(f)
                status_info.update({
                    "status": meta.get("status", "unknown"),
                    "start_time": meta.get("start_time"),
                    "end_time": meta.get("end_time"),
                    "duration_s": meta.get("duration_s"),
                    "error": meta.get("error")
                })

        # Try to load trace for additional info
        if os.path.exists(trace_file):
            with open(trace_file, "r") as f:
                trace = json.load(f)
                status_info.update({
                    "steps_completed": len([s for s in trace.get("steps", []) if s.get("success", False)]),
                    "total_steps": trace.get("metrics", {}).get("total_steps", 0)
                })

        return TaskStatus(**status_info)

    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Task not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get task status: {str(e)}")

@app.get("/api/v1/agent/results/{task_id}/cot")
async def get_chain_of_thought(task_id: str):
    """Get the chain of thought for a completed task."""
    try:
        return agent.get_cot(task_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get chain of thought: {str(e)}")

@app.get("/api/v1/agent/summary/{task_id}", response_model=SummaryResponse)
async def get_task_summary(task_id: str):
    """Get the summary of a completed task."""
    try:
        summary = agent.summarize(task_id)
        return SummaryResponse(task_id=task_id, summary=summary)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get task summary: {str(e)}")

@app.get("/api/v1/agent/results/{task_id}/files")
async def list_task_files(task_id: str):
    """List all files generated for a task."""
    try:
        task_dir = os.path.join(DATA_DIR, "output", task_id)
        if not os.path.exists(task_dir):
            raise HTTPException(status_code=404, detail="Task not found")

        files = []
        for filename in os.listdir(task_dir):
            filepath = os.path.join(task_dir, filename)
            if os.path.isfile(filepath):
                files.append({
                    "name": filename,
                    "size": os.path.getsize(filepath),
                    "modified": os.path.getmtime(filepath)
                })

        return {"task_id": task_id, "files": files}

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to list task files: {str(e)}")

@app.get("/api/v1/agent/results/{task_id}/download/{filename}")
async def download_task_file(task_id: str, filename: str):
    """Download a specific file from a task's output directory."""
    from fastapi.responses import FileResponse

    try:
        task_dir = os.path.join(DATA_DIR, "output", task_id)
        filepath = os.path.join(task_dir, filename)

        if not os.path.exists(filepath):
            raise HTTPException(status_code=404, detail="File not found")

        return FileResponse(
            path=filepath,
            filename=filename,
            media_type="application/octet-stream"
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to download file: {str(e)}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)