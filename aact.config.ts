import type { AactConfig } from "aact";

const config: AactConfig = {
  source: {
    type: "plantuml",
    path: "./docs/architecture/c4-container.puml",
  },
  rules: {
    // Остаются включёнными и для будущих внешних интеграций.
    acl: true,
    apiGateway: true,
    acyclic: true,
    // Тег repo отмечает API как единственного владельца SQLite на уровне L2.
    crud: true,
    dbPerService: true,
    cohesion: true,
    // Как и в исходной конфигурации, стабильность модулей пока не размечена.
    stableDependencies: false,
    commonReuse: true,
  },
};

export default config;
