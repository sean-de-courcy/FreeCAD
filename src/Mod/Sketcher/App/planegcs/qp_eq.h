// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2011 Konstantinos Poulios <logari81@gmail.com>          *
 *                                                                         *
 *   This file is part of the FreeCAD CAx development system.              *
 *                                                                         *
 *   This library is free software; you can redistribute it and/or         *
 *   modify it under the terms of the GNU Library General Public           *
 *   License as published by the Free Software Foundation; either          *
 *   version 2 of the License, or (at your option) any later version.      *
 *                                                                         *
 *   This library  is distributed in the hope that it will be useful,      *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
 *   GNU Library General Public License for more details.                  *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with this library; see the file COPYING.LIB. If not,    *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,         *
 *   Suite 330, Boston, MA  02111-1307, USA                                *
 *                                                                         *
 ***************************************************************************/
#include <vector>

#include <Eigen/Dense>

int qp_eq(
    Eigen::MatrixXd& H,
    Eigen::VectorXd& g,
    Eigen::MatrixXd& A,
    Eigen::VectorXd& c,
    Eigen::VectorXd& x,
    Eigen::MatrixXd& Y,
    Eigen::MatrixXd& Z
);

// FreeCAD-CH (ops#1455): the null space of A in Z, by the decomposition qp_eq uses and with its
// threshold; -1, and Z as it was, where qp_eq refuses A
int qp_null_space(const Eigen::MatrixXd& A, Eigen::MatrixXd& Z);

// FreeCAD-CH (ops#1601): the rows of A that depend on the others, by the same decomposition and threshold:
// without them qp_eq takes A. None where it takes A as it is
std::vector<int> qp_dependent_rows(const Eigen::MatrixXd& A);
