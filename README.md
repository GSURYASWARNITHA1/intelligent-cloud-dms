# Intelligent Cloud Document Management System (IC-DMS)

An AI-powered cloud document management platform built using **Python Flask, Supabase, PostgreSQL, and Google Gemini API**. It enables users to securely store, organize, search, summarize, and manage PDF documents through a centralized cloud-based application.
## Overview

Managing multiple PDF documents can make it difficult to find specific information, organize files, and maintain backups.

The Intelligent Cloud Document Management System addresses this problem by combining cloud computing capabilities with AI-powered document processing.

Users can upload documents, automatically categorize them, generate summaries, search document contents, and access their files through an authenticated application.

## LIVE DEMO:
https://intelligent-cloud-dms.onrender.com/
 
## Key Features

### 1. User Authentication
- Secure user registration and login using Supabase Auth.
- Multi-user document isolation.
- PostgreSQL Row Level Security (RLS).

### 2. Cloud Document Storage
- Upload and store PDF documents in private Supabase Storage.
- View and download stored documents.
- Track file size and upload dates.

### 3. AI-Powered Document Categorization
- Extract PDF text using PyMuPDF.
- Automatically classify documents into seven categories using Google Gemini.
- Allow users to manually change document categories.

### 4. Intelligent PDF Summarization
- Generate concise summaries using Google Gemini.
- Save summaries in PostgreSQL.
- Retrieve previously generated summaries without repeatedly calling the AI model.

### 5. Full-Text Search
- Search for keywords and phrases inside PDF documents.
- Use PostgreSQL `tsvector` and phrase matching.
- Display relevant text snippets.

### 6. AI Semantic Search
- Generate document embeddings using Gemini.
- Store 768-dimensional vectors using PostgreSQL pgvector.
- Search documents using natural-language queries.
- Retrieve semantically relevant document content.

### 7. Cloud Backup and Recovery
- Maintain separate cloud backup objects.
- Generate SHA-256 checksums for backup verification.
- Support document versioning and restoration.
- Provide a Recycle Bin with soft-delete and recovery.
- Configure backup retention policies.

## Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, Flask |
| Frontend | HTML, CSS, JavaScript |
| Authentication | Supabase Auth |
| Cloud Storage | Supabase Storage |
| Database | PostgreSQL |
| Database Security | Row Level Security (RLS) |
| Vector Search | pgvector |
| PDF Processing | PyMuPDF |
| AI Integration | Google Gemini API |
| Semantic Embeddings | Gemini Embeddings |

## System Architecture

```text
             USER
               |
               v
        Web Application
               |
               v
          Flask Backend
               |
       +-------+--------+
       |       |        |
       v       v        v
   Supabase  Gemini   PyMuPDF
   Services   API     PDF Text
       |       |      Extraction
       |       |
       v       v
   PostgreSQL  AI Summary
   + pgvector  Categorization
       |
       v
  Supabase Cloud Storage
       |
       v
  Document Access,
  Backup and Recovery
```

## Project Structure

```text
intelligent-cloud-dms/
│
├── app/
│   ├── routes/
│   ├── services/
│   ├── static/
│   └── templates/
│
├── sql/
│   └── supabase_schema.sql
│
├── tests/
│
├── .env.example
├── .gitignore
├── Procfile
├── render.yaml
├── requirements.txt
├── run.py
└── README.md
```

## Installation and Setup

### Prerequisites

- Python 3.10 or later
- Git
- Supabase account
- Google Gemini API key

### 1. Clone the Repository

```bash
git clone https://github.com/GSURYASWARNITHA1/intelligent-cloud-dms.git
```

```bash
cd intelligent-cloud-dms
```

### 2. Create a Virtual Environment

```bash
python -m venv .venv
```

Activate it on Windows:

```bash
.venv\Scripts\activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Supabase

1. Create a Supabase project.
2. Open the SQL Editor.
3. Execute `sql/supabase_schema.sql`.
4. Configure the required database, authentication, storage bucket, and security policies.

### 5. Configure Environment Variables

Create a `.env` file in the project root using `.env.example` as the template.

Add the required credentials:

- Supabase Project URL
- Supabase publishable key
- Supabase secret key (backend only)
- Google Gemini API key
- Required Gemini model configuration

**Important:** Never upload your `.env` file or API keys to GitHub.

### 6. Run the Application

```bash
python run.py
```

Open your browser:

```text
http://localhost:5000
```

## Cloud Computing Implementation

The project uses cloud computing for more than just file storage.

- **Cloud Storage:** Stores original PDF documents and backup objects remotely.
- **Cloud Database:** Maintains document metadata, extracted text, summaries, and embeddings.
- **Cloud Authentication:** Manages user registration and login.
- **Cloud Security:** Uses Row Level Security to isolate users' documents.
- **Cloud Accessibility:** Allows authenticated users to access their documents from different devices.
- **Cloud Integration:** Connects the Flask application with managed cloud services.

Google Gemini adds AI capabilities for summarization, categorization, and semantic search, while Supabase provides the core cloud infrastructure.

## Future Enhancements

- Support for additional document formats.
- Advanced document analytics.
- Improved document organization and filtering.
- Additional AI-powered document insights.

## Author

**Surya Swarnitha Gunupudi**



---

**Project:** Intelligent Cloud Document Management System  
**Domain:** Cloud Computing and Artificial Intelligence  
**Status:** Developed as an academic project.
