"""Демонстрационные задачи для стенда и начального заполнения PostgreSQL."""

from decimal import Decimal

from ..service import Step, TaskReference

TASK = TaskReference(
    task_id="2D920F",
    condition="Решите уравнение (1/6)^(x-2) = 6^x.",
    numeric_answer=Decimal(1),
    steps=[
        Step(
            id="s1",
            result="(6^(-1))^(x-2) = 6^(2-x)",
            skill_id="power_laws",
            hint="Как изменится знак показателя, если записать 1/6 как степень шестёрки?",
        ),
        Step(
            id="s2",
            result="6^(2-x) = 6^x, поэтому 2-x = x",
            hint="Что можно сказать о показателях равных степеней с основанием 6?",
        ),
        Step(
            id="s3",
            result="2 = 2x, x = 1",
            skill_id="linear_equation",
            hint="Проверь, с каким знаком ты перенёс слагаемое с x.",
        ),
    ],
)

CATALOG = {
    "practice-01": (
        "Умножение степеней",
        TaskReference(
            task_id="practice-01",
            condition="Решите уравнение 2^x · 2^3 = 64.",
            numeric_answer=Decimal(3),
            steps=[
                Step(
                    id="s1",
                    result="2^(x+3) = 2^6",
                    skill_id="power_laws",
                    hint="Как объединить множители с одинаковым основанием?",
                ),
                Step(
                    id="s2",
                    result="x+3=6, x=3",
                    skill_id="linear_equation",
                    hint="Сравни показатели степеней и вырази x.",
                ),
            ],
        ),
    ),
    "practice-02": (
        "Степень степени",
        TaskReference(
            task_id="practice-02",
            condition="Решите уравнение (3^x)^2 = 81.",
            numeric_answer=Decimal(2),
            steps=[
                Step(
                    id="s1",
                    result="3^(2x) = 3^4",
                    skill_id="power_laws",
                    hint="Как меняется показатель при возведении степени в степень?",
                ),
                Step(
                    id="s2",
                    result="2x=4, x=2",
                    skill_id="linear_equation",
                    hint="Приравняй показатели и раздели обе части на коэффициент при x.",
                ),
            ],
        ),
    ),
    "practice-03": (
        "Линейное уравнение со скобками",
        TaskReference(
            task_id="practice-03",
            condition="Решите уравнение 4(x − 2) = 2x + 6.",
            numeric_answer=Decimal(7),
            steps=[
                Step(
                    id="s1",
                    result="4x−8=2x+6",
                    hint="Умножь каждое слагаемое в скобках на 4.",
                ),
                Step(
                    id="s2",
                    result="2x=14, x=7",
                    skill_id="linear_equation",
                    hint="Собери слагаемые с x в одной части, числа в другой.",
                ),
            ],
        ),
    ),
    "practice-04": (
        "Линейное уравнение с дробью",
        TaskReference(
            task_id="practice-04",
            condition="Решите уравнение (x + 5)/3 = 4.",
            numeric_answer=Decimal(7),
            steps=[
                Step(
                    id="s1",
                    result="x+5=12, x=7",
                    skill_id="linear_equation",
                    hint="Умножь обе части уравнения на знаменатель.",
                ),
            ],
        ),
    ),
    TASK.task_id: ("Показательное уравнение", TASK),
    "demo-01": (
        "Линейное уравнение",
        TaskReference(
            task_id="demo-01",
            condition="Решите уравнение 3x + 7 = 22.",
            numeric_answer=Decimal(5),
            steps=[
                Step(
                    id="s1",
                    result="Вычитаем 7 из обеих частей, 3x = 15.",
                    skill_id="linear_equation",
                    hint="Что получится, если вычесть 7 из обеих частей?",
                ),
                Step(
                    id="s2",
                    result="Делим обе части на 3, x = 5.",
                    skill_id="linear_equation",
                    hint="На какое число нужно разделить обе части, чтобы остался x?",
                ),
            ],
        ),
    ),
    "demo-02": (
        "Площадь прямоугольника",
        TaskReference(
            task_id="demo-02",
            condition="Стороны прямоугольника 4 см и 6 см. Найдите площадь в см².",
            numeric_answer=Decimal(24),
            steps=[
                Step(
                    id="s1",
                    result="S = 4 · 6 = 24 см².",
                    hint="Как связана площадь прямоугольника с длинами его сторон?",
                ),
            ],
        ),
    ),
}
