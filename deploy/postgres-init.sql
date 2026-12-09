-- One database per owning service (Golden Rule 3: agents never share a database).
CREATE DATABASE gateway;
CREATE DATABASE mcp_orders;
CREATE DATABASE mcp_inventory;
CREATE DATABASE mcp_analytics;
CREATE DATABASE mcp_reviews;
CREATE DATABASE mcp_catalog;
CREATE DATABASE mcp_notify;
CREATE DATABASE agent_command;
CREATE DATABASE agent_knowledge;
CREATE DATABASE agent_support;
CREATE DATABASE agent_inventory;
CREATE DATABASE agent_insights;
CREATE DATABASE agent_marketing;
