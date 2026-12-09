**| [English](README_en.md) | [简体中文](README.md) | Español | [日本語](README_ja.md) |**

# AutoEpicSeven

Script de automatización para Epic Seven, basado en la segunda generación del framework Alas y adaptado de [StarRailCopilot](https://github.com/LmeSzinc/StarRailCopilot).

![gui](https://raw.githubusercontent.com/Rea1-ms/AutoEpicSeven/refs/heads/master/README.assets/gui_cn.png)

![setting](https://raw.githubusercontent.com/Rea1-ms/AutoEpicSeven/refs/heads/master/README.assets/setting_cn.png)

## Funciones

- **Farmeo**: Cacerías, Altar Espiritual, catalizadores del Episodio 4 y materiales de cambio de especialidad de Adin, la historia secundaria «Santa» 3-7 y misiones urgentes.
- **Recompensas**: Completa las misiones diarias, recoge recursos diarios y mensuales del Santuario con almacenamiento inteligente y reclama recompensas del pase de Arena, correos próximos a vencer y regalos de mascotas.
- **Invocaciones**: Usa automáticamente las invocaciones gratuitas diarias y las oportunidades gratuitas de la Casa de Mascotas. ~~(Las capturas de pantalla y el reconocimiento de los resultados de las invocaciones aún no son fiables)~~.
- **Arena**: Farmea rivales NPC de Arena y reclama las recompensas semanales de combate.
- **Tienda**: Compra automáticamente artículos diarios y semanales y artículos de la Tienda de Herencia.
- **Tienda secreta**: Actualiza automáticamente la tienda para comprar Marcadores de Pacto y Medallas Místicas.
- **Gremio**: Automatiza el Jefe Mundial, detecta y avisa sobre ataques de Guerra de Gremios, dona flores y pingüinos, reclama recompensas semanales y compra artículos semanales y mensuales de la tienda del gremio.
- **Automatización en segundo plano**: Inicia automáticamente el emulador y el juego, ejecuta tareas diarias y de resistencia en segundo plano, y muestra los recursos en el panel.
- **Eventos**: Se actualizan cuando hay tiempo.
- **Herramientas**: Funciones de ayuda para farmear la Exploración dimensional, comprar pingüinos, renovar las subestadísticas del equipo y más. Se actualizan cuando hay tiempo.

## Instalación

Descarga la aplicación portátil para Windows de 64 bits desde las [versiones publicadas en GitHub](https://github.com/Rea1-ms/AutoEpicSeven/releases). Consulta la [guía de escritorio](webapp/README.md) para descargar, iniciar o compilar la aplicación.

Instala `uv` y ejecuta estos comandos desde la carpeta raíz del proyecto para instalar las dependencias e iniciar la interfaz web local.

```shell
uv sync --locked --no-dev
uv run --no-sync gui.py --host 127.0.0.1
```

Mantén la terminal abierta y visita [la interfaz web local](http://127.0.0.1:22669). Si cambiaste el puerto, usa el que aparece en el registro de inicio.

[Guía de dispositivos compatibles](https://github.com/LmeSzinc/AzurLaneAutoScript/wiki/Emulator_cn), compatible con Windows, Mac, Linux y diversas formas de ejecutar el script.

> **¿Por qué usar un emulador?** Al ejecutar el script en el cliente de escritorio, la ventana del juego debe permanecer en primer plano. Probablemente no quieras perder el uso del ratón y el teclado mientras se ejecuta, por eso se recomienda usar un emulador.

## Desarrollo

- Se recomienda leer el código fuente y el historial de commits.
- Las solicitudes de extracción son bienvenidas. Elige cualquier área que te interese desarrollar.
- Hay un skill específico disponible; consulta [ALAS-Game-Porting-For-AutoEpicSeven](https://github.com/Rea1-ms/ALAS-Game-Porting-For-AutoEpicSeven).

> **¿Cómo agrego soporte para varios idiomas o servidores?** Es necesario adaptar los assets. Consulta la [sección "Agregar un Button" de la documentación de desarrollo](https://github.com/LmeSzinc/AzurLaneAutoScript/wiki/4.1.-Detection-objects#%E6%B7%BB%E5%8A%A0%E4%B8%80%E4%B8%AA-button).

## Acerca de Alas

AES se basa en el script de automatización de Honkai: Star Rail [StarRailCopilot](https://github.com/LmeSzinc/StarRailCopilot).
