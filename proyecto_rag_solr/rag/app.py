from flask import Flask, request, jsonify, render_template, Response, stream_with_context
import json
import re
import requests

app = Flask(__name__)

TEST = True

#SOLR_URL = "http://solr:8983/solr/mycore/select"
SOLR_URL = "http://host.docker.internal:8983/solr/micoleccion/select"
SOLR_QUERY_FIELDS = "name^3 author^3 series_t^2 cat genre_s _text_"
OLLAMA_URL = "http://ollama:11434/api/generate"

#La recuperación la hace mi App_Buscador
BUSCADOR_URL="http://host.docker.internal:8080/api/query"
MAX_CHARS_DOC=1200


def format_doc(doc):
    parts = []
    for key, value in doc.items():
        if key.startswith("_"):
            continue
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value)
        parts.append(f"{key}: {value}")
    return " | ".join(parts)

def search_solr(query, top_k=3):
    q = query.strip() if query and query.strip() else "*:*"
    if q != "*:*":
        q = re.sub(r"[¿?¡!\"'()\[\]{}:]", " ", q).strip() or "*:*"
    params = {
        "q": q,
        "defType": "edismax",
        "qf": SOLR_QUERY_FIELDS,
        "q.op": "OR",
        "mm": 1,
        "rows": top_k,
        "wt": "json"
    }
    try:
        response = requests.get(SOLR_URL, params=params, timeout=10)
        if TEST:
            print("Solr URL:", response.url, flush=True)
            print("Solr Status:", response.status_code, flush=True)
            print("Solr Body:", response.text, flush=True)
        data = response.json()
        if "response" not in data:
            err = data.get("error", {}).get("msg", data)
            return [f"Error de Solr ({response.status_code}): {err}"]
        docs = data["response"]["docs"]
        return [format_doc(doc) for doc in docs]
    except Exception as e:
        return [f"Error: {e}"]

#Pide los documentos a mi App_Buscador en lugar de a Solr directamente
#Devuelve: (textos para el prompt, documentos originales para mostrarlos en la web)
def buscar_en_mi_app(query,top_k=3):
    try:
        r=requests.get(BUSCADOR_URL,params={"q":query, "size":top_k},timeout=10)
        if TEST:
            print("Buscador URL: ",r.url,flush=True)
            print("Buscador Status: ",r.status_code,flush=True)
        data=r.json()
        if "docs" not in data:
            return [f"Error del buscador({r.status_code}): {data.get('error',data)}"], []
        resultados=[]
        for d in data["docs"]:
            texto=d.get("text") or ""
            if len(texto) > MAX_CHARS_DOC:
                texto=texto[:MAX_CHARS_DOC]+ "..."
            resultados.append(f"[Documento {d.get('id')}] {texto}")
        return resultados, data["docs"]
    except Exception as e:
        return [f"Error: {e}"], []

def call_model(prompt):
    payload = {
        #"model": "mistral",
        "model": "llama3.2:1b",
        "prompt": prompt,
        "stream": False
    }
    response = requests.post(OLLAMA_URL, json=payload)
    if TEST:
        print("Ollama Status:", response.status_code, flush=True)
        print("Ollama Body:", response.text, flush=True)
    data = response.json()
    if "response" not in data:
        return f"Error de Ollama ({response.status_code}): {data.get('error', data)}"
    return data["response"]

#Versión en streaming: devuelve la respuesta del modelo trozo a trozo
def stream_model(prompt):
    payload = {
        "model": "llama3.2:1b",
        "prompt": prompt,
        "stream": True
    }
    with requests.post(OLLAMA_URL, json=payload, stream=True, timeout=300) as r:
        for line in r.iter_lines():
            if not line:
                continue
            data = json.loads(line)
            if "error" in data:
                yield f"[Error de Ollama: {data['error']}]"
                break
            yield data.get("response", "")
            if data.get("done"):
                break

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/rag", methods=["POST"])
def rag_pipeline():
    query = request.json.get("query")
    # buscar_en_mi_app devuelve 2 cosas: (textos para el prompt, documentos originales para la web).
    # Esta ruta solo necesita los textos; el "_" descarta los documentos originales porque aquí no se usan.
    docs, _ = buscar_en_mi_app(query) #antes-> search_solr(query)
    context = "\n".join(docs) if docs else "No se encontraron documentos relevantes en Solr."
    prompt = f"Responde a la siguiente Pregunta: {query}.\nBásate principalmente en este Contexto:\n{context}\nRespuesta:"
    answer = call_model(prompt)

    if TEST:
        print(f"Contexto:\n{context}", flush=True)
        print(f"Prompt:\n{prompt}", flush=True)
        print(f"Answer:\n{answer}", flush=True)

    result = {"answer": answer, "test": TEST}
    if TEST:
        result["debug"] = {
            "context": context,
            "prompt": prompt,
            "answer": answer
        }
    return jsonify(result)

#Endpoint RAG en streaming (la web va mostrando la respuesta según se genera)
@app.route("/rag_stream", methods=["POST"])
def rag_stream():
    query = request.json.get("query")
    # docs -> textos para el prompt | docs_app -> documentos originales de la App_Buscador (para pintarlos en la web)
    docs, docs_app = buscar_en_mi_app(query)
    context = "\n\n".join(docs) if docs else "No se encontraron documentos relevantes."
    prompt = f"Responde a la siguiente Pregunta: {query}.\nBásate principalmente en este Contexto:\n{context}\nRespuesta:"

    def generar():
        # 0º los documentos recuperados, para mostrarlos como en la App_Buscador
        #    (solo los campos que se pintan: id, score, título y fragmento resaltados)
        yield json.dumps({"type": "docs", "docs": [
            {"id": d.get("id"), "score": d.get("score"),
             "titleHtml": d.get("titleHtml"), "snippetHtml": d.get("snippetHtml")}
            for d in docs_app]}) + "\n"
        # 1º el contexto y el prompt (modo TEST)
        if TEST:
            yield json.dumps({"type": "debug", "context": context, "prompt": prompt}) + "\n"
        # 2º la respuesta, trozo a trozo según la genera el modelo
        for trozo in stream_model(prompt):
            yield json.dumps({"type": "token", "text": trozo}) + "\n"
        yield json.dumps({"type": "done"}) + "\n"

    return Response(stream_with_context(generar()), mimetype="application/x-ndjson")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)