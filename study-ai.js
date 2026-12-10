let studyChatHistory = [];
let studyChatVersion = 0;
let teacherAiVersion = 0;

function appendAiParts(target, parts){
    for(const part of parts){
        const block = document.createElement("p");
        block.className = "ai-text";
        const characters = Array.from(part.text);
        let cursor = 0;
        const citations = [...part.citations].sort((a, b) => a.end - b.end);
        for(const citation of citations){
            const end = Math.min(citation.end, characters.length);
            if(end < cursor) continue;
            let url;
            try{
                url = new URL(citation.url);
            }catch{
                continue;
            }
            if(!["http:", "https:"].includes(url.protocol)) continue;
            block.append(characters.slice(cursor, end).join(""));
            const link = document.createElement("a");
            link.href = url.href;
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            link.textContent = citation.title;
            link.className = "ai-citation";
            block.append(" ", link);
            cursor = end;
        }
        block.append(characters.slice(cursor).join(""));
        target.append(block);
    }
}

function addChatMessage(author, parts){
    const chat = document.getElementById("studyChat");
    const item = document.createElement("article");
    item.className = author === "Tú" ? "ai-turn ai-turn-user" : "ai-turn";
    const name = document.createElement("strong");
    name.textContent = author;
    item.append(name);
    appendAiParts(item, parts);
    chat.append(item);
    chat.scrollTop = chat.scrollHeight;
    return item;
}

function clearStudyChat(){
    studyChatVersion++;
    studyChatHistory = [];
    document.getElementById("studyChat").replaceChildren();
    const form = document.getElementById("studyAiForm");
    form.reset();
    form.querySelector('[type="submit"]').disabled = false;
    document.getElementById("studyAiStatus").textContent = "";
}

function resetStudyAi(){
    clearStudyChat();
    teacherAiVersion++;
    const form = document.getElementById("teacherAiForm");
    form.reset();
    form.querySelector('[type="submit"]').disabled = false;
    const output = document.getElementById("teacherAiResult");
    output.replaceChildren();
    output.hidden = true;
    document.getElementById("teacherAiStatus").textContent = "";
}

async function askStudyAi(event){
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector('[type="submit"]');
    if(button.disabled) return;
    const input = document.getElementById("studyAiMessage");
    const message = input.value.trim();
    const status = document.getElementById("studyAiStatus");
    if(!message){
        status.textContent = "Escribe una consulta.";
        return;
    }
    const version = ++studyChatVersion;
    const account = verifiedAccountId;
    const belongsToSession = () => version === studyChatVersion && account === verifiedAccountId;
    const turn = addChatMessage("Tú", [{text:message, citations:[]}]);
    const history = studyChatHistory.slice(-8);
    button.disabled = true;
    status.textContent = "VCCI AI está preparando la respuesta…";
    try{
        const result = await authRequest("ai/chat", "POST", {
            mode:document.getElementById("studyAiMode").value, message, history
        }, false, 75000);
        if(!belongsToSession()) return;
        addChatMessage("VCCI AI", result.parts);
        const answer = result.parts.map(part => part.text).join("\n");
        studyChatHistory = [...history.slice(-6), {role:"user", content:message},
            {role:"assistant", content:answer.slice(0, 6000)}];
        if(input.value.trim() === message) input.value = "";
        status.textContent = result.incomplete ? "La respuesta quedó incompleta. Puedes pedir que continúe." : "";
    }catch(error){
        if(!belongsToSession()) return;
        turn.remove();
        status.textContent = error.message;
    }finally{
        if(belongsToSession()) button.disabled = false;
    }
}

async function askTeacherAi(event){
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector('[type="submit"]');
    if(button.disabled) return;
    const status = document.getElementById("teacherAiStatus");
    const data = new FormData(form);
    const files = data.getAll("files").filter(file => file.name);
    if(files.length > 4 || files.reduce((size, file) => size + file.size, 0) > 8 * 1024 * 1024){
        status.textContent = "Adjunta hasta cuatro archivos que sumen 8 MB como máximo.";
        return;
    }
    data.delete("files");
    files.forEach(file => data.append("files", file));
    const version = ++teacherAiVersion;
    const account = verifiedAccountId;
    const belongsToSession = () => version === teacherAiVersion && account === verifiedAccountId;
    const output = document.getElementById("teacherAiResult");
    button.disabled = true;
    status.textContent = "VCCI AI está preparando la propuesta…";
    try{
        const result = await authRequest("ai/review", "POST", data, false, 75000);
        if(!belongsToSession()) return;
        const heading = document.createElement("h3");
        heading.textContent = "Propuesta de revisión";
        output.replaceChildren(heading);
        appendAiParts(output, result.parts);
        output.hidden = false;
        status.textContent = result.incomplete ? "La propuesta quedó incompleta. Prueba con menos material." : "Propuesta lista.";
    }catch(error){
        if(belongsToSession()) status.textContent = error.message;
    }finally{
        if(belongsToSession()) button.disabled = false;
    }
}

document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("studyAiForm").addEventListener("submit", askStudyAi);
    document.getElementById("teacherAiForm").addEventListener("submit", askTeacherAi);
    document.getElementById("clearStudyChat").addEventListener("click", () => {
        clearStudyChat();
        document.getElementById("studyAiMessage").focus();
    });
});
