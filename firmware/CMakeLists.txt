cmake_minimum_required(VERSION 3.16)
set(PROJECT_VER "1.0.1")
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
idf_build_set_property(MINIMAL_BUILD ON)        # 仅编译所需组件
project(greenhouse)
