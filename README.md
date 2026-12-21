# intro-ai

Лабораторные работы по курсу «Введение в технологии искусственного интеллекта».

## Лабораторная работа № 1. Задача регрессии

- [Ноутбук с решением](lab1/lab1.ipynb)
- [Открыть в Google Colab](https://colab.research.google.com/github/danilin52/intro-ai/blob/main/lab1/lab1.ipynb)

В работе исследуется зависимость уровня инсулина (`Insulin`) от толщины кожной складки (`SkinThickness`) и индекса массы тела (`BMI`) на датасете Pima Indians Diabetes. Сравниваются линейная регрессия, LASSO, Ridge, ElasticNet и полиномиальные регрессии степеней 2, 5 и 10; для каждой модели вычислены `score` ($R^2$), MAE, MSE и RMSE.

## Лабораторная работа № 2. Задача классификации

- [Ноутбук с решением](lab2/lab2.ipynb)
- [Открыть в Google Colab](https://colab.research.google.com/github/danilin52/intro-ai/blob/main/lab2/lab2.ipynb)

На датасете Pima Indians Diabetes решается задача бинарной классификации (`Outcome`: 0 — здоров, 1 — диабет) с помощью SVM. Сравниваются четыре ядерные функции: линейная, полиномиальная, гауссова (RBF) и сигмоидная. Для каждой модели вычислены `score` (accuracy), precision, recall, F1 и ROC-AUC, построены матрицы ошибок.
