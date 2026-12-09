import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .storage import database, now

router = APIRouter()


class Layout(BaseModel):
    nome: str = Field(min_length=1, max_length=100)
    escopo: str = Field(min_length=1, max_length=200)
    colunas: list[str]
    filtros: dict[str, str | list[str]] = Field(default_factory=dict)
    ordenacao: dict[str, str | bool] = Field(default_factory=dict)
    padrao: bool = False


class View(BaseModel):
    nome: str = Field(min_length=1, max_length=100)
    configuracao: dict


@router.get('/api/layouts')
def layouts(escopo: str):
    with database() as conn:
        rows = conn.execute('SELECT * FROM layouts_grid WHERE escopo=? ORDER BY nome', (escopo,))
        return [dict(row, **{f: json.loads(row[f]) for f in ('colunas', 'filtros', 'ordenacao')},
                     padrao=bool(row['padrao'])) for row in rows]


@router.post('/api/layouts')
def save_layout(layout: Layout):
    with database() as conn:
        conn.execute('BEGIN IMMEDIATE')
        if layout.padrao:
            conn.execute('UPDATE layouts_grid SET padrao=0 WHERE escopo=?', (layout.escopo,))
        row = conn.execute("""
            INSERT INTO layouts_grid(nome, escopo, colunas, filtros, ordenacao, padrao, criado)
            VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(escopo,nome) DO UPDATE SET
            colunas=excluded.colunas, filtros=excluded.filtros, ordenacao=excluded.ordenacao, padrao=excluded.padrao
            RETURNING id
        """, (layout.nome, layout.escopo, json.dumps(layout.colunas), json.dumps(layout.filtros),
              json.dumps(layout.ordenacao), layout.padrao, now())).fetchone()
    return {'id': row['id']}


@router.delete('/api/layouts/{id}')
def delete_layout(id: int):
    with database() as conn:
        if not conn.execute('DELETE FROM layouts_grid WHERE id=?', (id,)).rowcount:
            raise HTTPException(404, 'Layout não encontrado')
    return {'id': id}


@router.get('/api/bi-views')
def views():
    with database() as conn:
        return [dict(row, configuracao=json.loads(row['configuracao']))
                for row in conn.execute('SELECT * FROM bi_views ORDER BY nome')]


@router.post('/api/bi-views')
def save_view(view: View):
    with database() as conn:
        row = conn.execute("""
            INSERT INTO bi_views(nome, configuracao, criado) VALUES(?, ?, ?)
            ON CONFLICT(nome) DO UPDATE SET configuracao=excluded.configuracao RETURNING id
        """, (view.nome, json.dumps(view.configuracao), now())).fetchone()
    return {'id': row['id']}


@router.delete('/api/bi-views/{id}')
def delete_view(id: int):
    with database() as conn:
        if not conn.execute('DELETE FROM bi_views WHERE id=?', (id,)).rowcount:
            raise HTTPException(404, 'Painel não encontrado')
    return {'id': id}
