/* positions.js — Cargos. La lista y el formulario están en departments.js */
const PositionsPage = catalogPage({
  page: 'PositionsPage', url: '/api/employees/positions', field: 'position_id', prefix: 'pos',
  one: 'cargo', many: 'cargos', title: 'Cargo',
  intro: 'Puestos de trabajo que se asignan a cada empleado.', example: 'Ej. Auxiliar contable',
});
