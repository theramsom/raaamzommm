# Study Hub

## Abrir Study Hub en este equipo

El registro, el inicio de sesión y el perfil usan ahora Python + Flask + SQLite.
La base `backend/data/accounts.sqlite3` conserva cada correo junto a su hash de
contraseña (scrypt). Las contraseñas originales no se guardan ni se envían de
vuelta al navegador. Las sesiones usan cookies HttpOnly y duran hasta 30 días;
cerrar sesión las revoca. Borrar los datos del navegador cierra la sesión, pero
no elimina la cuenta del servidor.

Desde PowerShell en la raíz del proyecto:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe study_hub.py
```

El comando abre la interfaz local. La terminal mantiene la aplicación disponible
hasta que pulses `Ctrl+C`. El proceso escucha únicamente en este equipo.
`backend/accounts_server.py` puede ejecutarse por separado como servicio de datos.
Las cuentas, las clases compartidas, las prácticas y VCCI AI se sirven desde
Python en el mismo puerto. El servicio Node anterior queda disponible como
referencia de la versión antigua. Sus clases no se trasladan automáticamente
a SQLite.

### Recorrido de una clase

1. El profesor crea la clase, elige una sección y comparte el código.
2. El alumno inicia sesión como estudiante y pega el código en **Clases**.
3. El profesor publica una práctica de respuestas breves desde **Prácticas**.
4. El alumno la entrega desde **Clases** y recibe retroalimentación inmediata.
   El profesor consulta aciertos por pregunta y entregas en **Avance**.

### VCCI AI

El alumno puede pedir explicaciones, verificar, corregir, comparar o investigar
en la web con fuentes. En **Revisión con IA**, el profesor puede adjuntar
hasta cuatro archivos por consulta, con un máximo de 8 MB entre todos.
El resultado es una propuesta que el docente revisa.

Python toma `OPENAI_API_KEY` del entorno o de `backend/.env`. Configura una
clave de un proyecto con acceso a la API Responses y mantén el archivo fuera de
Git. `OPENAI_MODEL` es opcional y su valor predeterminado es `gpt-5-mini`.
Solo se envían al proveedor los mensajes y adjuntos de la consulta.
Quita los datos personales de los trabajos antes de adjuntarlos.
Cada cuenta tiene un cupo de 30 consultas respondidas por día, compartido entre
las herramientas de VCCI AI. Se renueva a medianoche en Lima. Los fallos del
proveedor no consumen el cupo.

### Alcance y cuentas anteriores

- Las cuentas y los cambios de perfil se conservan en la base de datos local.
- Rendimiento registra en SQLite el tiempo de uso activo por día para estudiantes
  y usuarios personales. El registro se pausa al cambiar de ventana, ocultar la
  aplicación o pasar un minuto sin interacción.
- En Práctica puedes adjuntar materiales por materia, añadir preguntas con
  respuestas esperadas y corregir ejercicios o mini exámenes. Los materiales y
  la última corrección de cada materia se guardan por cuenta. Las preguntas de
  un archivo adjunto se añaden desde el editor.
- Las tareas se guardan por cuenta en SQLite y están disponibles desde cualquier
  navegador conectado al mismo servidor. Al entrar se incorporan las tareas
  guardadas localmente para esa cuenta. La pizarra se guarda en el navegador.
  Las anotaciones de horas anteriores se conservan en las copias de seguridad
  del perfil. El gráfico actual muestra los intervalos medidos automáticamente.
- Las cuentas creadas antes de este cambio eran locales: **no se importan
  automáticamente**. Debes registrarlas una vez en el nuevo servidor. Sus datos
  antiguos no se borran, pero quedan vinculados al identificador local anterior.
  Exporta una copia desde la versión anterior si necesitas conservarlos para
  una migración posterior. Restaurar una copia local no crea cuentas en Python.
- Para entrar al panel docente, selecciona **Profesor** al registrarte e inicia
  sesión con esa cuenta.

Pruebas del registro, persistencia, sesiones, perfiles y protecciones:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend -p test_accounts.py -v
```

Detalles de implementación: [hashes de Werkzeug](https://werkzeug.palletsprojects.com/en/stable/utils/#werkzeug.security.generate_password_hash)
y [SQLite de Python](https://docs.python.org/3/library/sqlite3.html).

## Publicar el piloto en Render

El archivo `render.yaml` publica la portada y la API bajo el mismo enlace HTTPS
de Render. Usa una instancia de pago con un disco persistente de 1 GB. SQLite
queda en `/var/data/accounts.sqlite3` y conserva las cuentas y las clases entre
reinicios y despliegues. Los cambios se despliegan manualmente desde el panel.

1. Sube el código a la rama que conectarás a Render. Mantén `backend/.env` y
   las bases locales fuera de Git.
2. En Render, elige **New → Blueprint**, conecta el repositorio y revisa el
   costo de la instancia y del disco antes de aplicar el plan.
3. Abre la URL asignada por Render. Comprueba que `/api/health` responde
   con `{"ok":true}` y que puedes crear una clase y entregar una práctica
   desde dos dispositivos. Usa cuentas de prueba.

El disco del primer despliegue empieza vacío. Las cuentas existentes en tu
computadora siguen en la base local. La clave de VCCI AI es opcional y, si lo
habilitas, debes agregar `OPENAI_API_KEY` en **Environment** del servicio.
Si conectas un dominio propio, añade su nombre a `STUDY_PUBLIC_HOSTS`;
separa varios nombres con comas. Render proporciona
`RENDER_EXTERNAL_HOSTNAME` para permitir automáticamente la URL asignada.

---

La descripción histórica a continuación corresponde a la versión anterior;
para ejecutar las cuentas actuales utiliza las instrucciones de Python de arriba.

Study Hub es una aplicación web para estudiantes que centraliza la organización académica, el control del tiempo de estudio y la gestión de tareas en una sola interfaz. Su propósito es facilitar la planificación personal, mejorar la productividad y ofrecer apoyo educativo mediante una herramienta visual, clara y funcional.

> [!IMPORTANT]
> Este proyecto funciona como un prototipo académico y de productividad orientado a uso personal o educativo, con una experiencia moderna y un asistente de IA para apoyo didáctico.

## Descripción general

La plataforma combina una interfaz amigable con funcionalidades de organización estudiantil, permitiendo:

- administrar tareas por prioridad, materia y fecha,
- monitorizar horas de estudio,
- registrar ideas y apuntes rápidos,
- personalizar el perfil del estudiante,
- permitir que las cuentas de profesor creen clases y compartan un código,
- mostrar la opción de unirse a clase a estudiantes y usuarios personales, desactivada mientras se implementa,
- consultar dudas académicas con un asistente basado en IA.

## Funciones destacadas

> [!TIP]
> La sección más importante de la aplicación es su conjunto de funciones académicas y de productividad, diseñadas para sostener la organización diaria del estudiante.

### 1. Gestión de tareas

- Crear tareas con nombre, materia, prioridad, fecha y descripción.
- Marcar tareas como completadas o pendientes.
- Eliminar elementos no deseados.
- Filtrar por estado y categoría.

### 2. Control del tiempo de estudio

- Registrar sesiones de estudio.
- Visualizar métricas generales de rendimiento.
- Monitorear el progreso académico de forma rápida.

### 3. Pizarra interactiva

- Anotar ideas, conceptos o apuntes rápidos.
- Mantener una libreta visual para actividades mentales o esquemas.

### 4. Perfil de estudiante

- Editar datos personales del usuario.
- Personalizar la experiencia académica dentro de la app.

### 5. Asistente de IA

- Resolver dudas educativas mediante consultas en lenguaje natural.
- Brindar apoyo para conceptos, procedimientos y explicaciones académicas.

### 6. Sección de aprendizaje

- Consultar estrategias para organizar el estudio, recordar activamente y repasar de forma gradual.
- Acceder directamente al asistente de IA desde las recomendaciones.

### 7. Guardado y copias de seguridad

- Las tareas, horas, actividad, pizarra y perfiles personales se guardan en el navegador.
- Las clases se guardan en el backend: en un archivo local durante las pruebas o en Supabase cuando se configura el modo en la nube.
- **Perfil → Copia de seguridad** exporta y restaura los datos locales del navegador. No exporta ni borra las clases compartidas del backend.

El archivo de copia puede contener nombres, correos y datos académicos; guárdalo en
un lugar privado. La copia no sincroniza tareas ni perfiles entre dispositivos.

## Características principales

- Landing page moderna y visualmente limpia.
- Navegación por secciones dentro de la aplicación.
- Tema oscuro con acentos verdes y transiciones suaves.
- Interfaz responsiva y centrada en la experiencia del usuario.
- Panel administrativo con opciones de gestión académica.
- Backend con Express para integración con IA.

## Stack tecnológico

- HTML5
- CSS3
- JavaScript vanilla
- Node.js
- Express
- OpenAI API
- Dotenv
- CORS

## Estructura del proyecto

```text
mipaginawebrecuperación/
├── index.html                # Página principal
├── css.css                   # Estilos del frontend
├── app.js                    # Lógica del frontend
├── backend/
│   ├── .env.example          # Plantilla de variables de entorno
│   ├── package.json          # Dependencias del backend
│   ├── schema.sql            # Tabla para clases compartidas en Supabase
│   └── server.js             # Servidor Express, clases e IA
└── README.md                 # Documentación del proyecto
```

El frontend mantiene cada tecnología en su propio archivo: `index.html` contiene
la estructura, `css.css` los estilos y `app.js` la lógica de la aplicación. El
backend permanece separado en `backend/`.

## Iniciar el servicio local de clases

Desde la carpeta `backend`:

```bash
npm install
```

Opcionalmente, crea un archivo `.env` tomando como referencia `.env.example`.
No necesitas una clave de OpenAI para probar la gestión de clases. El backend
guarda las clases en `backend/data/classes.json` mientras no esté configurado
Supabase:

```env
PORT=3000
```

Luego inicia el backend:

```bash
npm start
```

La aplicación se conecta al servicio de clases por el puerto 3000 del equipo.

Si las variables de Supabase están configuradas, las clases se guardan en la nube;
si no, se usa el archivo local. Las clases compartidas no verifican la identidad
del usuario: cualquier persona que obtenga un código puede intentar unirse.

El acceso de esta versión también es local al navegador: reutiliza `studyAccounts`,
guarda la contraseña como un hash PBKDF2 y mantiene la sesión en ese mismo
navegador. No es autenticación multiusuario para producción ni sincroniza cuentas
entre dispositivos. Los registros incluyen `email` y `accountType` (`teacher`,
`student` o `personal`) para que Study Hub Core pueda migrarlos; la autenticación
del servidor Python deberá validar las credenciales y gestionar las sesiones en
el servidor antes de publicar el servicio. El acceso no modifica ni sustituye la
API actual de clases.

## Uso del asistente IA

El backend expone un endpoint para responder preguntas educativas:

```http
POST /api/ia
```

Ejemplo de solicitud JSON:

```json
{
  "pregunta": "Explícame cómo resolver una ecuación de segundo grado paso a paso."
}
```

## Requisitos del proyecto

- Navegador moderno.
- Node.js instalado.
- Clave válida de OpenAI solo si se quiere utilizar el asistente IA.

## Nota del proyecto

> [!WARNING]
> Study Hub se encuentra en una etapa beta y está diseñado como un prototipo funcional para uso educativo y académico. Su almacenamiento en navegador y la integración con IA son apropiados para demostración, pruebas y aprendizaje.

## Mejoras futuras

- Integración con base de datos real.
- Autenticación y perfiles de usuario más completos.
- Mejoras de UX/UI y experiencia visual.
- Personalización avanzada del asistente IA.
- Exportación de reportes y estadísticas académicas.

## Licencia

Este proyecto se distribuye con fines educativos y de aprendizaje. Puede adaptarse, reutilizarse y modificarse libremente según las necesidades del usuario.

---

## Resumen ejecutivo

Study Hub se presenta como una herramienta académica práctica y visual, ideal para estudiantes que desean organizar su tiempo, controlar sus tareas y obtener ayuda rápida en sus actividades de estudio. Su estructura sencilla, su enfoque didáctico y sus funciones integradas lo convierten en una propuesta útil tanto como prototipo funcional como base para futuras mejoras.
