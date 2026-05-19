import sqlite3
import os


# =====================================================================
# 1. УРОВЕНЬ БАЗЫ ДАННЫХ (DATA ACCESS LAYER)
# =====================================================================
class DatabaseManager:
    """Класс для управления низкоуровневым подключением к СУБД SQLite."""

    def __init__(self, db_path="university_gradebook.db"):
        self.db_path = db_path
        self.init_db()

    def _get_connection(self):
        """Создает соединение и обязательно включает поддержку внешних ключей."""
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def init_db(self):
        """Инициализирует схему реляционной базы данных (создание таблиц)."""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Таблица студентов
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS students (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    student_group TEXT NOT NULL
                )
            """
            )

            # Таблица учебных дисциплин (предметов)
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS subjects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE
                )
            """
            )

            # Таблица оценок с каскадным удалением (ON DELETE CASCADE)
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS grades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id INTEGER NOT NULL,
                    subject_id INTEGER NOT NULL,
                    grade INTEGER NOT NULL,
                    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
                    FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE
                )
            """
            )
            conn.commit()


# =====================================================================
# 2. УРОВЕНЬ БИЗНЕС-ЛОГИКИ (BUSINESS LOGIC LAYER / СЕРВЕРНАЯ ЧАСТЬ)
# =====================================================================
class GradebookService:
    """Сервисный класс, реализующий бизнес-логику учета успеваемости."""

    def __init__(self, db_manager):
        self.db = db_manager

    def add_student(self, name: str, student_group: str) -> int:
        """Регистрирует нового студента в базе данных."""
        with self.db._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO students (name, student_group) VALUES (?, ?)",
                (name, student_group),
            )
            conn.commit()
            return cursor.lastrowid

    def delete_student(self, student_id: int):
        """Удаляет студента из ИС. Оценки удаляются автоматически по каскадному правилу."""
        with self.db._get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("SELECT id FROM students WHERE id = ?", (student_id,))
            if not cursor.fetchone():
                raise ValueError(f"Студент с системным ID {student_id} не найден.")

            cursor.execute("DELETE FROM students WHERE id = ?", (student_id,))
            conn.commit()

    def ensure_subject_exists(self, subject_name: str) -> int:
        """Проверяет наличие предмета и добавляет его, если он отсутствует."""
        with self.db._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    "INSERT INTO subjects (name) VALUES (?)", (subject_name,)
                )
                conn.commit()
                return cursor.lastrowid
            except sqlite3.IntegrityError:
                cursor.execute(
                    "SELECT id FROM subjects WHERE name = ?", (subject_name,)
                )
                return cursor.fetchone()[0]

    def add_grade(self, student_id: int, subject_name: str, grade: int):
        """Выставляет оценку студенту по заданному предмету."""
        subject_id = self.ensure_subject_exists(subject_name)

        with self.db._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM students WHERE id = ?", (student_id,))
            if not cursor.fetchone():
                raise ValueError(
                    f"Студент с ID {student_id} отсутствует в системе."
                )

            cursor.execute(
                "INSERT INTO grades (student_id, subject_id, grade) VALUES (?, ?, ?)",
                (student_id, subject_id, grade),
            )
            conn.commit()

    def update_grade(
        self, student_id: int, subject_name: str, old_grade: int, new_grade: int
    ):
        """Находит существующую оценку и обновляет её значение."""
        with self.db._get_connection() as conn:
            cursor = conn.cursor()

            # Проверяем, существует ли предмет
            cursor.execute(
                "SELECT id FROM subjects WHERE name = ?", (subject_name,)
            )
            subj_row = cursor.fetchone()
            if not subj_row:
                raise ValueError(f"Дисциплина '{subject_name}' не найдена.")
            subject_id = subj_row[0]

            # Ищем запись оценки для конкретного студента по конкретному предмету
            cursor.execute(
                """
                SELECT id FROM grades 
                WHERE student_id = ? AND subject_id = ? AND grade = ?
            """,
                (student_id, subject_id, old_grade),
            )
            grade_row = cursor.fetchone()

            if not grade_row:
                raise ValueError(
                    f"Запись с оценкой {old_grade} по предмету '{subject_name}' для данного студента не найдена."
                )

            # Обновляем запись по её уникальному первичному ключу
            grade_record_id = grade_row[0]
            cursor.execute(
                "UPDATE grades SET grade = ? WHERE id = ?",
                (new_grade, grade_record_id),
            )
            conn.commit()

    def get_performance_report(self) -> list:
        """Формирует комплексный аналитический отчет об успеваемости студентов."""
        with self.db._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, name, student_group FROM students")
            students_rows = cursor.fetchall()

            report = []
            for s_id, name, group in students_rows:
                cursor.execute(
                    """
                    SELECT s.name, g.grade 
                    FROM grades g
                    JOIN subjects s ON g.subject_id = s.id
                    WHERE g.student_id = ?
                """,
                    (s_id,),
                )
                grades_data = cursor.fetchall()

                subjects_map = {}
                total_sum = 0
                grades_count = 0

                for subj_name, grade_val in grades_data:
                    if subj_name not in subjects_map:
                        subjects_map[subj_name] = []
                    subjects_map[subj_name].append(grade_val)
                    total_sum += grade_val
                    grades_count += 1

                avg_grade = total_sum / grades_count if grades_count > 0 else 0.0

                report.append(
                    {
                        "id": s_id,
                        "name": name,
                        "group": group,
                        "grades": subjects_map,
                        "average": round(avg_grade, 2),
                    }
                )
            return report


# =====================================================================
# 3. КЛИЕНТСКИЙ УРОВЕНЬ ПРЕДСТАВЛЕНИЯ (PRESENTATION LAYER / КЛИЕНТ)
# =====================================================================
class ConsoleClient:
    """Класс интерфейса пользователя, имитирующий работу терминала клиента."""

    def __init__(self, service: GradebookService):
        self.service = service

    def run(self):
        while True:
            print("\n" + "=" * 50)
            print("ИНФОРМАЦИОННАЯ СИСТЕМА УЧЕТА УСПЕВАЕМОСТИ")
            print("=" * 50)
            print("1. Регистрация нового студента")
            print("2. Добавление оценки в ведомость")
            print("3. Изменение существующей оценки")
            print("4. Вывод сводного отчета успеваемости")
            print("5. Удаление студента из системы")
            print("6. Завершение сессии")
            print("=" * 50)

            choice = input("Выберите пункт меню: ").strip()

            if choice == "1":
                name = input("Введите ФИО студента: ").strip()
                group = input("Введите учебную группу (напр., ИКБО-01-23): ").strip()
                if name and group:
                    new_id = self.service.add_student(name, group)
                    print(
                        f"✅ Операция успешна. Студенту присвоен системный ID: {new_id}"
                    )
                else:
                    print("❌ Ошибка: Поля не могут быть пустыми.")

            elif choice == "2":
                try:
                    student_id = int(input("Введите системный ID студента: "))
                    subject = input("Введите наименование дисциплины: ").strip()
                    grade = int(input("Введите оценку (2, 3, 4, 5): "))

                    if grade < 2 or grade > 5:
                        print("❌ Ошибка: Неверный формат оценки (допустимо 2-5).")
                        continue
                    if not subject:
                        print("❌ Ошибка: Наименование дисциплины пустое.")
                        continue

                    self.service.add_grade(student_id, subject, grade)
                    print("✅ Оценка успешно занесена в базу данных.")
                except ValueError as e:
                    print(f"❌ Отказ системы: Неверный формат ввода или {e}")

            elif choice == "3":
                try:
                    student_id = int(input("Введите системный ID студента: "))
                    subject = input("Введите наименование дисциплины: ").strip()
                    old_grade = int(input("Введите оценку, которую хотите изменить: "))
                    new_grade = int(input("Введите новую оценку (2, 3, 4, 5): "))

                    if new_grade < 2 or new_grade > 5:
                        print("❌ Ошибка: Неверный формат новой оценки.")
                        continue

                    self.service.update_grade(
                        student_id, subject, old_grade, new_grade
                    )
                    print("✅ Изменения успешно сохранены в базе данных.")
                except ValueError as e:
                    print(f"❌ Отказ системы: {e}")

            elif choice == "4":
                report = self.service.get_performance_report()
                if not report:
                    print("ℹ️ База данных пуста. Записи отсутствуют.")
                    continue

                print("\n" + "#" * 65)
                print(
                    f"{'ID':<4} | {'ФИО Студента':<25} | {'Группа':<12} | {'Ср. балл'}"
                )
                print("#" * 65)
                for item in report:
                    print(
                        f"{item['id']:<4} | {item['name']:<25} | {item['group']:<12} | {item['average']}"
                    )
                    if item["grades"]:
                        print("     [Ведомость по предметам]:")
                        for subj, grades in item["grades"].items():
                            grades_str = ", ".join(map(str, grades))
                            print(f"       • {subj}: {grades_str}")
                print("#" * 65)

            elif choice == "5":
                try:
                    student_id = int(
                        input("Введите системный ID студента для удаления: ")
                    )
                    self.service.delete_student(student_id)
                    print(
                        "✅ Студент и все связанные с ним оценки успешно удалены."
                    )
                except ValueError as e:
                    print(f"❌ Отказ системы: {e}")

            elif choice == "6":
                print("🔌 Сессия закрыта. Клиентское приложение отключено.")
                break
            else:
                print("❌ Некорректный выбор. Пожалуйста, повторите ввод.")


# =====================================================================
# ТОЧКА ВХОДА В СИСТЕМУ
# =====================================================================
if __name__ == "__main__":
    db_manager = DatabaseManager()
    business_service = GradebookService(db_manager)
    client_app = ConsoleClient(business_service)
    client_app.run()