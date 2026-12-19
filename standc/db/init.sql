-- Stand C: test database of the 'Electronic dean's office' (synthetic, deterministic).
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;   -- N2b: execution time of the queries
SELECT setseed(0.42);
CREATE TABLE groups   (id int PRIMARY KEY, name text, course int);
CREATE TABLE students (id int PRIMARY KEY, group_id int REFERENCES groups, full_name text, email text, year int);
CREATE TABLE teachers (id int PRIMARY KEY, full_name text, dept text);
CREATE TABLE rooms    (id int PRIMARY KEY, name text, seats int);
CREATE TABLE courses  (id int PRIMARY KEY, title text, credits numeric(3,1), course int);
CREATE TABLE lessons  (id serial PRIMARY KEY, group_id int, day int, slot int, parity int,
                       course_id int, teacher_id int, room_id int, kind text);
CREATE TABLE grades   (student_id int, course_id int, semester int, score int, PRIMARY KEY (student_id, course_id));
CREATE TABLE electives (id int PRIMARY KEY, title text, teacher_id int, capacity int, min_avg int, course int);
CREATE TABLE prerequisites (elective_id int, course_id int, PRIMARY KEY (elective_id, course_id));
CREATE TABLE enrollments (student_id int, elective_id int, PRIMARY KEY (student_id, elective_id));

INSERT INTO groups SELECT g, 'Група ' || g, 1 + (g - 1) % 4 FROM generate_series(1, 120) g;
INSERT INTO students SELECT s, 1 + (s - 1) % 120, 'Студент ' || s, 'student' || s || '@example.edu', 2022 + (s % 4)
  FROM generate_series(1, 3600) s;
INSERT INTO teachers SELECT t, 'Викладач ' || t, 'Кафедра ' || (1 + t % 12) FROM generate_series(1, 150) t;
INSERT INTO rooms SELECT r, 'Ауд. ' || (100 + r), 20 + (r % 5) * 15 FROM generate_series(1, 80) r;
INSERT INTO courses SELECT c, 'Дисципліна ' || c, 3 + (c % 4), 1 + (c - 1) % 4 FROM generate_series(1, 200) c;
INSERT INTO lessons (group_id, day, slot, parity, course_id, teacher_id, room_id, kind)
  SELECT g, d, sl, p, 1 + floor(random() * 200)::int, 1 + floor(random() * 150)::int,
         1 + floor(random() * 80)::int, (ARRAY['лекція','практичне','лабораторне'])[1 + floor(random() * 3)::int]
  FROM generate_series(1, 120) g, generate_series(1, 5) d, generate_series(1, 4) sl, generate_series(0, 1) p;
INSERT INTO grades
  SELECT s, c, 1 + (c % 8), 40 + floor(random() * 61)::int
  FROM generate_series(1, 3600) s, generate_series(1, 200) c
  WHERE (s * 7 + c * 13) % 6 = 0;
INSERT INTO electives SELECT e, 'Вибіркова дисципліна ' || e, 1 + floor(random() * 150)::int,
  25 + (e % 4) * 10, 60 + (e % 5) * 5, 2 + e % 3 FROM generate_series(1, 80) e;
INSERT INTO prerequisites SELECT DISTINCT e, 1 + ((e * 17 + k * 31) % 200) FROM generate_series(1, 80) e, generate_series(1, 3) k;
INSERT INTO enrollments SELECT DISTINCT s, 1 + ((s * 11 + k * 29) % 80) FROM generate_series(1, 3600) s, generate_series(1, 3) k;

CREATE INDEX ON lessons (group_id);
CREATE INDEX ON grades (student_id);
CREATE INDEX ON grades (course_id);
CREATE INDEX ON enrollments (elective_id);
CREATE INDEX ON students (group_id);
ANALYZE;
