const classroomSections = ["General", "A", "B", "C", "D"];
let classroomLoad = 0;

function openClassModal(){
    if(!verifiedAccountId) return;
    showTeacherPage("classes");
    document.getElementById("classModal").classList.add("open");
    document.getElementById("className").focus();
}

function closeClassModal(){
    document.getElementById("classModal").classList.remove("open");
}

async function createClass(){
    const button = document.getElementById("saveClassButton");
    const name = document.getElementById("className");
    const code = document.getElementById("classCode");
    const section = document.getElementById("classSection");
    if(button.disabled) return;
    button.disabled = true;
    try{
        const classroom = await authRequest("classes", "POST", {
            name:name.value, code:code.value, section:section.value
        });
        name.value = "";
        code.value = "";
        section.value = "General";
        closeClassModal();
        toast(`Clase creada. Comparte el código ${classroom.code}.`);
        await renderClasses();
    }catch(error){
        toast(error.message);
    }finally{
        button.disabled = false;
    }
}

function renderTeacherClasses(classes){
    document.getElementById("teacherClassCount").textContent = classes.length;
    document.getElementById("teacherEnrollmentCount").textContent =
        classes.reduce((total, item) => total + item.studentCount, 0);
    document.getElementById("teacherClasses").innerHTML = classes.map(item => `
        <div class="class-item">
            <div><strong>${escapeHTML(item.name)}</strong>
            <span>${item.section === "General" ? "General" : "Sección " + item.section} · Código <b>${escapeHTML(item.code)}</b></span></div>
            <button class="secondary" type="button" data-remove-class="${item.id}">Eliminar</button>
        </div>`).join("") || '<p class="empty">Crea tu primera clase para compartir un código.</p>';
    document.getElementById("teacherEnrollments").innerHTML = classes.map(item => `
        <div class="class-item"><div><strong>${escapeHTML(item.name)}</strong>
        <span>${item.studentCount} ${item.studentCount === 1 ? "inscripción" : "inscripciones"}</span>
        ${item.students.length ? `<span>${item.students.map(escapeHTML).join(", ")}</span>` : ""}
        </div></div>
    `).join("") || '<p class="empty">Aquí verás las inscripciones cuando crees una clase.</p>';
    document.getElementById("teacherSections").innerHTML = classroomSections.map(section => {
        const names = classes.filter(item => item.section === section).map(item => escapeHTML(item.name));
        return `<li><strong>${section === "General" ? section : "Sección " + section}</strong>
            <span>${names.join(", ") || "Sin clases"}</span></li>`;
    }).join("");
    const selector = document.getElementById("assignmentClass");
    const previous = selector.value;
    selector.replaceChildren(...classes.map(item => new Option(item.name, item.id)));
    if(classes.some(item => item.id === previous)) selector.value = previous;
    if(!classes.length) selector.append(new Option("Crea una clase primero", ""));
    document.getElementById("publishAssignment").disabled = !classes.length;
}

function renderStudentClasses(classes){
    document.getElementById("studentClasses").innerHTML = classes.map(item => `
        <div class="class-item">
            <div><strong>${escapeHTML(item.name)}</strong><span>Código ${escapeHTML(item.code)}</span></div>
            <button class="secondary" type="button" data-remove-class="${item.id}">Salir</button>
        </div>`).join("") || '<p class="empty">Todavía no perteneces a una clase.</p>';
}

function correctionsList(corrections){
    return `<ol class="study-results">${corrections.map(item => `
        <li><strong>${escapeHTML(item.prompt)}</strong>
            <span>Respuesta: ${escapeHTML(item.answer)}</span>
            <span>${item.correct ? "Correcta" : "Respuesta esperada: " + escapeHTML(item.expected)}</span>
        </li>`).join("")}</ol>`;
}

function renderTeacherResults(assignments){
    document.getElementById("teacherResults").innerHTML = assignments.map(item => `
        <article class="study-box">
            <h3>${escapeHTML(item.title)}</h3>
            <p class="muted">${escapeHTML(item.classroom)} · ${item.submissions.length}
                ${item.submissions.length === 1 ? "entrega" : "entregas"}</p>
            <ol class="study-results">${item.questions.map(question => `
                <li><strong>${escapeHTML(question.prompt)}</strong>
                    <span>${question.correct} de ${item.submissions.length} respuestas correctas</span></li>
            `).join("")}</ol>
            ${item.submissions.map(submission => `
                <details><summary>${escapeHTML(submission.name)} ·
                    ${submission.corrections.filter(answer => answer.correct).length}/${item.questions.length}</summary>
                    ${correctionsList(submission.corrections)}
                </details>`).join("")}
        </article>`).join("") || '<p class="empty">Publica una práctica para empezar a ver resultados.</p>';
}

function renderStudentAssignments(assignments){
    const target = document.getElementById("studentAssignments");
    const drafts = new Map(Array.from(target.querySelectorAll("form"), form => [
        form.dataset.assignment, Array.from(form.querySelectorAll("input"), input => input.value)
    ]));
    target.innerHTML = assignments.map(item => `
        <article class="study-box">
            <h3>${escapeHTML(item.title)}</h3>
            <p class="muted">${escapeHTML(item.classroom)} · ${item.corrections ? "Entregada" : "Por resolver"}</p>
            ${item.corrections
                ? correctionsList(item.corrections)
                : `<form class="study-form" data-assignment="${item.id}">
                    ${item.questions.map((question, index) => `
                        <label class="study-answer">
                            <span>${index + 1}. ${escapeHTML(question)}</span>
                            <input required maxlength="300" name="answer">
                        </label>`).join("")}
                    <button class="primary" type="submit">Entregar práctica</button>
                    <p role="status"></p>
                </form>`}
        </article>`).join("") || '<p class="empty">Las prácticas que publique tu profesor aparecerán aquí.</p>';
    for(const form of target.querySelectorAll("form")){
        const answers = drafts.get(form.dataset.assignment);
        if(answers) form.querySelectorAll("input").forEach((input, index) => {
            input.value = answers[index] || "";
        });
    }
}

async function renderClasses(){
    const role = accounts.find(account => String(account.id) === verifiedAccountId)?.accountType;
    if(role !== "teacher" && role !== "student") return;
    const account = verifiedAccountId;
    const load = ++classroomLoad;
    const teacher = role === "teacher";
    try{
        const [{classes}, {assignments}] = await Promise.all([
            authRequest("classes"), authRequest("classes/assignments")
        ]);
        if(account !== verifiedAccountId || load !== classroomLoad) return;
        if(teacher){
            document.getElementById("teacherOverviewStatus").textContent = "";
            renderTeacherClasses(classes);
            renderTeacherResults(assignments);
        }else{
            document.getElementById("joinClassStatus").textContent = "";
            renderStudentClasses(classes);
            renderStudentAssignments(assignments);
        }
    }catch(error){
        if(account !== verifiedAccountId || load !== classroomLoad) return;
        document.getElementById(teacher ? "teacherOverviewStatus" : "joinClassStatus").textContent = error.message;
        toast(error.message);
    }
}

function addAssignmentQuestion(){
    const questions = document.getElementById("assignmentQuestions");
    if(questions.children.length >= 10) return;
    const question = document.createElement("fieldset");
    question.className = "study-box study-question";
    question.innerHTML = `
        <legend>Pregunta ${questions.children.length + 1}</legend>
        <label class="study-answer"><span>Enunciado</span><input name="prompt" maxlength="500" required></label>
        <label class="study-answer"><span>Respuesta esperada</span><input name="answer" maxlength="160" required></label>
        <button class="secondary" type="button" data-remove-question>Quitar pregunta</button>`;
    questions.append(question);
    refreshQuestionControls();
    return question;
}

function refreshQuestionControls(){
    const questions = document.getElementById("assignmentQuestions");
    document.getElementById("addAssignmentQuestion").disabled = questions.children.length >= 10;
    Array.from(questions.children).forEach((question, index) => {
        question.querySelector("legend").textContent = `Pregunta ${index + 1}`;
        question.querySelector("button").hidden = questions.children.length === 1;
    });
}

function resetAssignmentQuestions(){
    document.getElementById("assignmentQuestions").replaceChildren();
    addAssignmentQuestion();
}

function resetClassroom(){
    classroomLoad++;
    document.getElementById("assignmentForm").reset();
    document.getElementById("joinClassForm").reset();
    document.getElementById("assignmentStatus").textContent = "";
    document.getElementById("joinClassStatus").textContent = "";
    document.getElementById("className").value = "";
    document.getElementById("classCode").value = "";
    document.getElementById("classSection").value = "General";
    closeClassModal();
    resetAssignmentQuestions();
    renderTeacherClasses([]);
    renderTeacherResults([]);
    renderStudentClasses([]);
    renderStudentAssignments([]);
}

async function submitClassroomForm(event, status, action){
    event.preventDefault();
    const form = event.target;
    const submit = form.querySelector('[type="submit"]');
    if(submit.disabled) return;
    const account = verifiedAccountId;
    submit.disabled = true;
    status.textContent = "";
    try{
        const update = await action(form);
        if(account === verifiedAccountId) await update();
    }catch(error){
        if(account === verifiedAccountId) status.textContent = error.message;
    }finally{
        if(account === verifiedAccountId) submit.disabled = false;
    }
}

document.addEventListener("DOMContentLoaded", () => {
    resetAssignmentQuestions();
    document.getElementById("addAssignmentQuestion").addEventListener("click", () => {
        addAssignmentQuestion()?.querySelector("input").focus();
    });
    document.getElementById("assignmentQuestions").addEventListener("click", event => {
        if(!event.target.matches("[data-remove-question]")) return;
        event.target.closest("fieldset").remove();
        refreshQuestionControls();
        document.getElementById("addAssignmentQuestion").focus();
    });
    document.getElementById("assignmentForm").addEventListener("submit", event => {
        submitClassroomForm(event, document.getElementById("assignmentStatus"), async form => {
            const classId = document.getElementById("assignmentClass").value;
            const questions = Array.from(form.querySelectorAll("fieldset"), fieldset => ({
                prompt:fieldset.querySelector('[name="prompt"]').value,
                answer:fieldset.querySelector('[name="answer"]').value
            }));
            await authRequest(`classes/${classId}/assignments`, "POST", {
                title:document.getElementById("assignmentTitle").value, questions
            });
            return async () => {
                document.getElementById("assignmentTitle").value = "";
                resetAssignmentQuestions();
                document.getElementById("assignmentStatus").textContent = "Práctica publicada. Tus alumnos ya pueden resolverla.";
                await renderClasses();
            };
        });
    });
    document.getElementById("joinClassForm").addEventListener("submit", event => {
        submitClassroomForm(event, document.getElementById("joinClassStatus"), async form => {
            const {classroom} = await authRequest("classes/join", "POST", {
                code:document.getElementById("joinClassCode").value
            });
            return async () => {
                form.reset();
                await renderClasses();
                toast(`Te uniste a ${classroom.name}.`);
            };
        });
    });
    document.getElementById("studentAssignments").addEventListener("submit", event => {
        submitClassroomForm(event, event.target.querySelector('[role="status"]'), async form => {
            const data = new FormData(form);
            const result = await authRequest(`classes/assignments/${form.dataset.assignment}/submit`, "POST", {
                answers:data.getAll("answer")
            });
            return () => {
                const currentForm = document.getElementById("studentAssignments")
                    .querySelector(`[data-assignment="${form.dataset.assignment}"]`);
                if(currentForm){
                    currentForm.closest("article").querySelector(".muted").textContent = "Entregada";
                    currentForm.outerHTML = correctionsList(result.corrections);
                }
                toast("Práctica entregada.");
            };
        });
    });
    for(const [id, teacher] of [["teacherClasses", true], ["studentClasses", false]]){
        document.getElementById(id).addEventListener("click", async event => {
            const button = event.target.closest("[data-remove-class]");
            if(!button) return;
            if(teacher && !confirm("¿Eliminar esta clase, sus prácticas y sus entregas?")) return;
            button.disabled = true;
            try{
                await authRequest(`classes/${button.dataset.removeClass}`, "DELETE");
                await renderClasses();
            }catch(error){
                toast(error.message);
                button.disabled = false;
            }
        });
    }
    document.getElementById("classModal").addEventListener("keydown", event => {
        if(event.key === "Escape") closeClassModal();
        if(event.key === "Enter" && event.target.matches("input")) createClass();
    });
});
