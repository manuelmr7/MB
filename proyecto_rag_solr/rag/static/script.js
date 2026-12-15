async function sendQuery() {
  const query = document.getElementById("query").value;
  const responseElement = document.getElementById("response");
  const debugSection = document.getElementById("debug-section");
  const debugAnswer = document.getElementById("debug-answer");
  document.getElementById("docs").innerHTML = "";   // borra los documentos de la consulta anterior

  responseElement.textContent = "Consultando...";
  debugSection.style.display = "none";
  debugAnswer.textContent = "";

  try {
    const res = await fetch("/rag_stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: query })
    });

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let answer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const lines = buffer.split("\n");
      buffer = lines.pop();   // la última línea puede estar a medias

            for (const line of lines) {
        if (!line.trim()) continue;
        const msg = JSON.parse(line);

        if (msg.type === "docs") {
          // Documentos recuperados por la App_Buscador: se pintan igual que en su index.html
          const cont = document.getElementById("docs");
          msg.docs.forEach(doc => {
            const div = document.createElement("div");
            div.className = "doc";
            // titleHtml y snippetHtml ya vienen escapados desde la App_Buscador (solo traen <mark>)
            div.innerHTML = `<h3>${doc.titleHtml}</h3>
              <div class="info">Doc ${doc.id} · score ${doc.score?.toFixed(2)}</div>
              <p>${doc.snippetHtml}</p>`;
            cont.appendChild(div);
          });
        } else if (msg.type === "debug") {
          document.getElementById("debug-context").textContent = msg.context;
          document.getElementById("debug-prompt").textContent = msg.prompt;
          debugSection.style.display = "block";
        } else if (msg.type === "token") {
          answer += msg.text;
          responseElement.textContent = answer;
          debugAnswer.textContent = answer;
        }
      }
    }
  } catch (err) {
    responseElement.textContent = `Error al consultar: ${err}`;
  }
}