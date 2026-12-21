import sqlite3

conexion = sqlite3.connect("gym.db")
cursor = conexion.cursor()

# 1. Insertamos un registro de entrenamiento (Press de Banca es id=1, Sentadilla es id=2)
cursor.execute("""
    INSERT INTO registros (ejercicio_id, peso, repeticiones, series, fecha)
    VALUES (?, ?, ?, ?, ?)
""", (1, 60.0, 10, 4, "2026-12-21"))

conexion.commit()

# 2. Leemos cruzando las dos tablas con INNER JOIN
cursor.execute("""
    SELECT 
        ejercicios.nombre, 
        ejercicios.grupo_muscular, 
        registros.peso, 
        registros.repeticiones, 
        registros.series, 
        registros.fecha
    FROM registros
    INNER JOIN ejercicios ON registros.ejercicio_id = ejercicios.id
""")

resultados = cursor.fetchall()

print("--- TUS ENTRENAMIENTOS ---")
for fila in resultados:
    print(f"Ejercicio: {fila[0]} ({fila[1]}) | {fila[3]}x{fila[4]} con {fila[2]} kg | Fecha: {fila[5]}")

conexion.close()