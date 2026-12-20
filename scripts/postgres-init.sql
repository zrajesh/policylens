-- Local development only (docker-compose.yml): the application role and its databases.
CREATE ROLE policylens LOGIN CREATEDB;
CREATE DATABASE policylens OWNER policylens;
CREATE DATABASE policylens_test OWNER policylens;
