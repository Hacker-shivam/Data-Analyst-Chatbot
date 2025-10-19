from flask import Flask, request, jsonify
from google import genai
import psycopg2
import os
from flask_cors import CORS # Import CORS

app = Flask(__name__)
CORS(app) # Enable CORS for all routes

# --- Configuration ---
# METHOD 1 (Recommended for testing): Directly paste your API Key here.
# REMEMBER TO REMOVE THIS BEFORE SHARING!
GEMINI_API_KEY = "AIzaSyBJm_n-Zvq9tu7MwVi8gzyqSGxi6rCcgNA"

# METHOD 2 (Best Practice - uncomment to use): Load from an environment variable named GEMINI_API_KEY
# GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY") 

# Your PostgreSQL Configuration
DATABASE_URL = "dbname=intern user=postgres password=847101 host=localhost" 

# Initialize Gemini Client (will crash if GEMINI_API_KEY is None)
try:
    client = genai.Client(api_key=GEMINI_API_KEY)
except ValueError:
    print("FATAL ERROR: Gemini API Key is missing or invalid.")
    exit(1)


# --- Database Schema Retrieval (Crucial for Gemini) ---
# Function to get the structure of your database tables
def get_db_schema():
    conn = None
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor()
        
        # This query fetches table names and their column definitions
        cur.execute("""
            SELECT 
                table_name, 
                column_name, 
                data_type 
            FROM information_schema.columns 
            WHERE table_schema = 'public'
            ORDER BY table_name, ordinal_position;
        """)
        
        schema = {}
        for table, column, data_type in cur.fetchall():
            if table not in schema:
                schema[table] = []
            schema[table].append(f"{column} ({data_type})")

        schema_text = "\n\n".join([
            f"Table: {t}\nColumns: {', '.join(c)}" for t, c in schema.items()
        ])
        return schema_text
        
    except (Exception, psycopg2.Error) as error:
        # This is where the error from the database will be printed to the console
        print(f"Error while connecting to PostgreSQL or fetching schema: {error}")
        return "Schema unavailable."
    finally:
        if conn:
            conn.close()


# --- Main Chat Endpoint ---
@app.route('/chat', methods=['POST'])
def chat():
    user_question = request.json.get('question')
    db_schema = get_db_schema()

    if db_schema == "Schema unavailable.":
         return jsonify({"answer": "Sorry, I can't connect to the database to retrieve the schema. Please check the connection details."})

    # 1. Prompt Gemini to generate SQL
    sql_generation_prompt = f"""
    You are an expert SQL generator for a PostgreSQL database.
    
    The database schema is:\n{db_schema}\n
    
    Based on the user's question, generate *only* the single best SQL query. 
    Do not add any explanation, text, or markdown, just the SQL.
    Question: "{user_question}"
    """
    
    # ... (rest of the /chat function remains the same)
    try:
        # Using gemini-2.5-flash for faster responses
        response_sql = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=sql_generation_prompt,
        )
        sql_query = response_sql.text.strip().replace("```sql", "").replace("```", "").strip()
        print(f"Generated SQL: {sql_query}")
        
    except Exception as e:
        return jsonify({"answer": f"Error generating SQL: {e}"})

    # 2. Execute SQL Query
    conn = None
    query_result = "No data found."
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor()
        cur.execute(sql_query)
        
        # Fetch data and column names
        column_names = [desc[0] for desc in cur.description]
        data = cur.fetchall()
        
        # Format result for the LLM
        result_rows = [dict(zip(column_names, row)) for row in data]
        query_result = str(result_rows) # Convert the list of dicts to a string

    except psycopg2.Error as e:
        query_result = f"Database Error: {e}"
        print(f"Database Error: {e}")
    finally:
        if conn:
            conn.close()

    # 3. Prompt Gemini to generate the final natural language answer
    final_answer_prompt = f"""
    The user asked: "{user_question}"
    
    The SQL query executed was: "{sql_query}"
    
    The database result is:\n{query_result}\n
    
    Analyze the result and provide a clear, concise, natural language answer to the user's original question.
    If the result is an error or shows 'No data found.', inform the user politely.
    """
    
    try:
        response_answer = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=final_answer_prompt,
        )
        final_answer = response_answer.text
        return jsonify({"answer": final_answer})

    except Exception as e:
        return jsonify({"answer": f"Error generating final answer: {e}"})

if __name__ == '__main__':
    app.run(debug=True)