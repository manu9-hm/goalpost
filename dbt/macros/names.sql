{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name or target.schema }}
{%- endmacro %}

{# Dates arrive as YYMMDD. Every date in this data is in the 1900s, which to_date alone does not promise. #}
{% macro yymmdd(column) -%}
    to_date('19' || left({{ column }}, 6), 'YYYYMMDD')
{%- endmacro %}
