import sqlite3

# 1. Nos conectamos a la base de datos (si 'gym.db' no existe, lo crea automáticamente)
conexion = sqlite3.connect("gym.db")
cursor = conexion.cursor()

# 2. Creamos la tabla 'ejercicios'
cursor.execute("""
CREATE TABLE IF NOT EXISTS ejercicios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    grupo_muscular TEXT NOT NULL
)
""")

# 3. Creamos la tabla 'registros' conectada a 'ejercicios'
cursor.execute("""
CREATE TABLE IF NOT EXISTS registros (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ejercicio_id INTEGER NOT NULL,
    peso REAL NOT NULL,
    repeticiones INTEGER NOT NULL,
    series INTEGER NOT NULL,
    fecha TEXT NOT NULL,
    FOREIGN KEY (ejercicio_id) REFERENCES ejercicios (id)
)
""")

# 4. Guardamos dos ejercicios de ejemplo
cursor.execute("INSERT INTO ejercicios (nombre, grupo_muscular) VALUES (?, ?)", ("Press de Banca", "Pecho"))
cursor.execute("INSERT INTO ejercicios (nombre, grupo_muscular) VALUES (?, ?)", ("Sentadilla", "Pierna"))

# 5. Confirmamos los cambios y cerramos la conexión
conexion.commit()
conexion.close()

print("Base de datos 'gym.db' creada y lista con tus tablas!")