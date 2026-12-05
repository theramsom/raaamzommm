"use strict";

const practiceSubject = document.getElementById("practiceSubject");
const practiceStatus = document.getElementById("practiceStatus");
const practiceFiles = document.getElementById("practiceFiles");
const practiceQuestions = document.getElementById("practiceQuestions");
const practiceStart = document.getElementById("practiceStart");
const practiceAttempt = document.getElementById("practiceAttempt");
const practiceAttemptFields = document.getElementById("practiceAttemptFields");
const practiceResults = document.getElementById("practiceResults");
let practiceView = null;
let practiceBank = [];

function practiceElement(tag, text, className){
    const element = document.createElement(tag);
    if(text) element.textContent = text;
    if(className) element.className = className;
    return element;
}

function practiceButton(text, action){
    const button = practiceElement("button", text, "secondary");
    button.type = "button";
    button.addEventListener("click", action);
    return button;
}

function resetPractice(){
    practiceView = null;
    practiceBank = [];
    practiceStart.disabled = true;
    practiceStatus.textContent = "";
    practiceFiles.replaceChildren();
    practiceQuestions.replaceChildren();
    practiceAttemptFields.replaceChildren();
    practiceAttempt.hidden = true;
    practiceResults.hidden = true;
    document.getElementById("practiceFileForm").reset();
    document.getElementById("practiceQuestionForm").reset();
}

async function openPractice(){
    const view = {account:trackingAccount, subject:practiceSubject.value};
    practiceView = view;
    practiceStart.disabled = true;
    practiceStatus.textContent = "Cargando la materia…";
    if(!practiceAttempt.hidden) practiceAttempt.hidden = true;
    practiceResults.hidden = true;
    practiceFiles.replaceChildren();
    practiceQuestions.replaceChildren();
    try{
        const data = await authRequest(`practice/${view.subject}`);
        if(practiceView !== view) return;
        practiceBank = data.questions;
        practiceStart.disabled = !practiceBank.length;
        practiceFiles.replaceChildren(...data.files.map(file => {
            const row = practiceElement("div", "", "practice-row");
            const link = practiceElement("a", file.name);
            link.href = `/api/auth/practice/files/${encodeURIComponent(file.id)}`;
            link.download = file.name;
            const size = Math.max(1, Math.round(file.size / 1024));
            const details = practiceElement("div");
            details.append(link, practiceElement("p", `${size.toLocaleString("es-PE")} KB`, "muted"));
            row.append(details, practiceButton("Quitar", () => removePracticeItem("files", file.id, file.name)));
            return row;
        }));
        if(!data.files.length){
            practiceFiles.append(practiceElement("p", "Todavía no hay archivos adjuntos.", "muted"));
        }
        practiceQuestions.replaceChildren(...practiceBank.map(question => {
            const row = practiceElement("div", "", "practice-row");
            const actions = practiceElement("div", "", "practice-actions");
            actions.append(practiceButton("Resolver", () => startPractice([question])));
            if(question.id !== "example"){
                actions.append(practiceButton("Quitar", () => removePracticeItem("questions", question.id, question.prompt)));
            }
            row.append(practiceElement("strong", question.prompt), actions);
            return row;
        }));
        renderPracticeResult(data.lastResult);
        practiceStatus.textContent = "";
    }catch(error){
        if(practiceView === view) practiceStatus.textContent = error.message;
    }
}

function startPractice(questions){
    practiceAttemptFields.replaceChildren(...questions.map((question, index) => {
        const field = practiceElement("div", "", "form");
        const input = practiceElement("textarea");
        input.id = `practice-response-${index}`;
        input.name = question.id;
        input.rows = 2;
        input.maxLength = 200;
        input.required = true;
        const label = practiceElement("label", question.prompt);
        label.htmlFor = input.id;
        field.append(label, input);
        return field;
    }));
    practiceAttempt.hidden = false;
    practiceAttemptFields.querySelector("textarea").focus();
}

function renderPracticeResult(result){
    practiceResults.hidden = !result;
    if(!result) return;
    document.getElementById("practiceScore").textContent = `${result.correct} de ${result.total} respuestas correctas`;
    document.getElementById("practiceCorrections").replaceChildren(...result.corrections.map(item => {
        const row = practiceElement("li", "", "practice-correction");
        row.append(
            practiceElement("strong", item.prompt),
            practiceElement("p", item.correct ? "Correcta" : "Por revisar", "practice-verdict"),
            practiceElement("p", `Tu respuesta fue «${item.answer}».`),
            practiceElement("p", `Respuesta esperada «${item.expected}».`)
        );
        if(item.explanation) row.append(practiceElement("p", item.explanation, "muted"));
        return row;
    }));
}

async function removePracticeItem(kind, id, label){
    if(!confirm(`¿Quieres quitar «${label}» de esta materia?`)) return;
    const view = practiceView;
    try{
        await authRequest(`practice/${kind}/${encodeURIComponent(id)}`, "DELETE");
        if(practiceView === view) await openPractice();
    }catch(error){
        if(practiceView === view) practiceStatus.textContent = error.message;
    }
}

async function savePracticeForm(event, endpoint, buildPayload, onSuccess){
    event.preventDefault();
    const form = event.currentTarget;
    const submit = form.querySelector('[type="submit"]');
    const view = practiceView;
    if(submit.disabled || !view?.account || view.account !== trackingAccount) return;
    const data = new FormData(form);
    submit.disabled = true;
    try{
        const result = await authRequest(`practice/${endpoint}`, "POST", buildPayload(data, view.subject));
        if(practiceView === view){
            form.reset();
            await onSuccess(result);
        }
    }catch(error){
        if(practiceView === view) practiceStatus.textContent = error.message;
    }finally{
        submit.disabled = false;
    }
}

practiceSubject.addEventListener("change", () => {
    document.getElementById("practiceFileForm").reset();
    document.getElementById("practiceQuestionForm").reset();
    openPractice();
});
practiceStart.addEventListener("click", () => startPractice(practiceBank.slice(0, 5)));
document.getElementById("practiceCancel").addEventListener("click", () => {
    practiceAttempt.hidden = true;
    practiceStart.focus();
});
document.getElementById("practiceFileForm").addEventListener("submit", event =>
    savePracticeForm(event, "files", (data, subject) => {
        data.set("subject", subject);
        return data;
    }, openPractice)
);
document.getElementById("practiceQuestionForm").addEventListener("submit", event =>
    savePracticeForm(event, "questions", (data, subject) => ({subject, ...Object.fromEntries(data)}), openPractice)
);
document.getElementById("practiceAttemptForm").addEventListener("submit", event =>
    savePracticeForm(event, "review", (data, subject) => ({subject, answers:Object.fromEntries(data)}), result => {
        practiceStatus.textContent = "";
        practiceAttempt.hidden = true;
        renderPracticeResult(result);
        document.getElementById("practiceResultsTitle").focus();
    })
);
