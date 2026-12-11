# FlopShot controller firmware (ESP-IDF project)
cmake_minimum_required(VERSION 3.16)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)

# The version of the application description (esp_app_desc_t) is FW_VERSION of main/main.c,
# the version of the hello record. Thus there is one source of the version. Without this line,
# ESP-IDF takes the version from "git describe". The capture app compares the two versions
# after a firmware update (issue #195).
file(STRINGS "${CMAKE_CURRENT_LIST_DIR}/main/main.c" FLOPSHOT_FW_VERSION_LINE
     REGEX "^#define[ \t]+FW_VERSION[ \t]+\"[^\"]+\"")
list(LENGTH FLOPSHOT_FW_VERSION_LINE FLOPSHOT_FW_VERSION_LINES)
if(NOT FLOPSHOT_FW_VERSION_LINES EQUAL 1)
    message(FATAL_ERROR "main/main.c must have exactly one line '#define FW_VERSION \"x.y.z\"'")
endif()
string(REGEX REPLACE "^#define[ \t]+FW_VERSION[ \t]+\"([^\"]+)\".*$" "\\1"
       FLOPSHOT_FW_VERSION "${FLOPSHOT_FW_VERSION_LINE}")
set(PROJECT_VER "${FLOPSHOT_FW_VERSION}")
# Configure again when main/main.c changes, so that a new FW_VERSION gets into the description.
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${CMAKE_CURRENT_LIST_DIR}/main/main.c")

project(flopshot)
