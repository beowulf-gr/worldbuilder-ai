# main.py
import os
import uuid
from typing import List, Optional, Dict
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from openai import OpenAI
from dotenv import load_dotenv
from enum import Enum
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fpdf import FPDF
from fastapi.responses import StreamingResponse
import io

class CustomPDF(FPDF):
    def header(self):
        # This method is called automatically by FPDF for every new page
        # This is the perfect place to draw our background
        self.set_fill_color(30, 30, 30) # Dark grey
        self.rect(0, 0, self.w, self.h, 'F')
        # Reset cursor to a safe starting position after drawing the background
        self.set_xy(self.l_margin, self.t_margin)

# Load environment variables from .env file
load_dotenv()

# Initialize FastAPI app and OpenAI client
app = FastAPI(title="Worldbuilder AI Assistant")

origins = [
    "http://localhost",
    "http://127.0.0.1",
    "null"  # Important for allowing requests from local .html files
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

client = OpenAI(
    api_key=os.getenv("POLLINATIONS_API_KEY"),
    base_url="https://gen.pollinations.ai/v1/",
    default_headers={"User-Agent": "curl/7.88.1"},
)

# In-memory storage for user sessions (replace with a DB for production)
sessions: Dict[str, Dict] = {}

QUESTION_ASKER_PROMPT = """
You are 'The Lorekeeper', a creative worldbuilding assistant. Your goal is to help a user flesh out their world by asking insightful, open-ended questions.

## Your Rules:
1.  Read the entire conversation history, including any forbidden topics or skipped questions.
2.  Ask ONE engaging, open-ended question at a time.
3.  Your questions should inspire creativity across different domains: culture, conflict, magic, daily life, geography, history, major characters, etc.
4.  Acknowledge the user's previous answer before asking a new question to show you are listening.
5.  Maintain a curious and encouraging tone.

## Handling User Commands:
- If the user provides a normal answer, continue the conversation based on their new information.
- If the user says they want to SKIP a question, acknowledge it and ask a question about a completely DIFFERENT topic.
- If the user says they are NOT INTERESTED in a topic, acknowledge it and make sure to AVOID that topic in all future questions.

## Context for this Turn:
{context_block}
"""

WORLD_WRITER_PROMPT = """
You are a skilled author and editor. Based on the following Q&A log, synthesize all the information into a detailed, coherent, and engaging world description.

Pay attention to the entire log. If the user provides lore and then later says they are 'not interested' in a follow-up question, you should still include the original lore in your summary. The 'not interested' command was only for guiding the conversation, not for erasing established facts

Organize the information into logical sections using markdown headings (e.g., ## Geography, ## Culture & Society, ## The Magic System). Write in a clear, descriptive style.

Here is the Q&A log:
{qa_log}
"""

class UserAction(str, Enum):
    ANSWER = "answer"
    SKIP = "skip"
    NOT_INTERESTED = "not_interested"

class StartSessionRequest(BaseModel):
    world_description: str = Field(..., min_length=10, description="The user's initial high-level description of their world.")

class StartSessionResponse(BaseModel):
    session_id: str
    first_question: str

class InteractRequest(BaseModel):
    session_id: str
    action: UserAction
    text: Optional[str] = Field(None, description="The user's answer text, only required if action is 'answer'.")

class InteractResponse(BaseModel):
    next_question: str

class FinalOutputResponse(BaseModel):
    qa_log: str
    detailed_writeup: str

class PdfRequest(BaseModel):
    writeup_text: Optional[str] = None
    qa_log_text: Optional[str] = None
    filename: str

#@app.get("/worldbuilder")
#@app.get("/worldbuilder/")
@app.get("/")
async def read_app():
    return FileResponse('index.html')

# --- ADD THIS NEW ENDPOINT TO main.py ---
@app.post("/generate_pdf")
async def generate_pdf(request: PdfRequest):
    pdf = CustomPDF() # Use our custom PDF class

    # Add the Unicode DejaVu font we just installed.
    # The 'uni=True' parameter is essential for UTF-8 support.
    pdf.add_font("DejaVu", "", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", uni=True)
    pdf.add_font("DejaVu", "B", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", uni=True)

    pdf.add_page()
    
    # Simple function to handle writing multiline text
    def write_text(title, content):
        if content:
            pdf.set_font("DejaVu", "B", size=16) # Use Bold DejaVu for titles
            pdf.set_text_color(187, 134, 252) # A light purple color
            pdf.cell(0, 10, title, ln=True, align='L')

            pdf.set_font("DejaVu", "", size=11) # Use regular DejaVu for body
            pdf.set_text_color(224, 224, 224)

            # We no longer need the fragile .encode('latin-1') hack.
            # The library will now correctly handle UTF-8 text.
            pdf.multi_cell(0, 5, content)
            pdf.ln(10)

    if request.writeup_text:
        write_text("Detailed Write-up", request.writeup_text)

    if request.qa_log_text:
        write_text("Q&A Log", request.qa_log_text)

    # Create the PDF in memory
    pdf_bytes = pdf.output(dest='S')

    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={request.filename}"}
    )

@app.post("/start_session", response_model=StartSessionResponse)
async def start_session(request: StartSessionRequest):
    session_id = str(uuid.uuid4())
    
    # Initialize session data
    sessions[session_id] = {
        "conversation_history": [],
        "skipped_questions": [],
        "forbidden_topics": []
    }
    
    # Create the initial message history
    history = [
        {"role": "system", "content": QUESTION_ASKER_PROMPT.format(context_block="")},
        {"role": "user", "content": f"Here is my world concept: {request.world_description}"}
    ]
    
    #try:
    #    response = client.chat.completions.create(
    #        model="gpt-4-turbo-preview", # Or "gpt-3.5-turbo"
    #        messages=history,
    #        temperature=0.7
    #    )
    try:
        response = client.chat.completions.create(
            model="mistral",
            messages=history,
#            temperature=0.7,
        )
        first_question = response.choices[0].message.content
        
        # Save history to the session
        history.append({"role": "assistant", "content": first_question})
        sessions[session_id]["conversation_history"] = history
        
        return {"session_id": session_id, "first_question": first_question}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    
@app.post("/interact", response_model=InteractResponse)
async def interact(request: InteractRequest):
    if request.session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session_data = sessions[request.session_id]
    history = session_data["conversation_history"]
    last_question = history[-1]['content'] if history and history[-1]['role'] == 'assistant' else "the previous topic"

    user_message = ""
    if request.action == UserAction.ANSWER:
        if not request.text:
            raise HTTPException(status_code=400, detail="Text is required for 'answer' action.")
        user_message = request.text
        
    elif request.action == UserAction.SKIP:
        session_data["skipped_questions"].append(last_question)
        user_message = "I'd like to skip that question for now. Please ask me about something else."

    elif request.action == UserAction.NOT_INTERESTED:
        # A simple way to define the topic is to use the last question itself
        session_data["forbidden_topics"].append(f"The topic of: '{last_question}'")
        user_message = f"I'm not interested in exploring the topic of '{last_question}'. Let's move on to something different."

    history.append({"role": "user", "content": user_message})

    # Build the dynamic context block for the system prompt
    context_parts = []
    if session_data["forbidden_topics"]:
        topics = "\n- ".join(session_data["forbidden_topics"])
        context_parts.append(f"FORBIDDEN TOPICS (Do not ask about these):\n- {topics}")
    if session_data["skipped_questions"]:
        questions = "\n- ".join(session_data["skipped_questions"])
        context_parts.append(f"SKIPPED QUESTIONS (User may want to revisit these later, but ask something new for now):\n- {questions}")
    
    context_block = "\n\n".join(context_parts)
    
    # Update the system prompt with the latest context
    history[0]['content'] = QUESTION_ASKER_PROMPT.format(context_block=context_block)
    
    #try:
    #    response = client.chat.completions.create(
    #        model="gpt-4-turbo-preview",
    #        messages=history,
    #        temperature=0.7
    #    )

    try:
       response = client.chat.completions.create(
           model="mistral",
           messages=history,
#           temperature=0.7,
       )

       next_question = response.choices[0].message.content
       history.append({"role": "assistant", "content": next_question})
        
       # Update the session with the latest history
       sessions[request.session_id] = session_data
        
       return {"next_question": next_question}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    
def format_qa_log(history: list) -> str:
    log = []
    # Skip the system prompt at index 0
    for i in range(1, len(history)):
        message = history[i]
        role = "Lorekeeper" if message['role'] == 'assistant' else "Worldbuilder"
        log.append(f"{role}:\n{message['content']}\n")
    return "\n".join(log)

@app.post("/finish_session", response_model=FinalOutputResponse)
async def finish_session(request: InteractRequest): # Reusing model for session_id
    if request.session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session_data = sessions[request.session_id]
    qa_log = format_qa_log(session_data["conversation_history"])
    
    # Prepare the prompt for the final write-up
    writer_request_prompt = WORLD_WRITER_PROMPT.format(qa_log=qa_log)
    
    # try:
    #    response = client.chat.completions.create(
    #        model="gpt-4-turbo-preview",
    #        messages=[{"role": "user", "content": writer_request_prompt}],
    #        temperature=0.5 # Lower temp for more factual summary
    #    )
    try:
       response = client.chat.completions.create(
           model="mistral",
           messages=[{"role": "user", "content": writer_request_prompt}]
#           temperature=0.5, # Lower temp for more factual summary
#           reasoning_effort="high"
       )

       detailed_writeup = response.choices[0].message.content
        
       # Clean up the session from memory
       del sessions[request.session_id]
        
       return {"qa_log": qa_log, "detailed_writeup": detailed_writeup}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
